"""Synthetic panel sessions. Run with Python 3.11+ and NumPy."""
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs/modeling"))
from cloth_supports import audit, check_panel_change


class PanelChange(unittest.TestCase):
    def test_one_facing(self):
        panels = ["lead", "lead", "rear", "body"]
        before = [13, 13, 13, 7]
        def check(field):
            return check_panel_change("bend", panels, before, field, expected="lead")

        self.assertEqual(check([26, 13, 13, 7]), {"lead": 1})
        for field, why in [
            (before, "lead=0"),
            ([13, 13, 26, 7], "rear=1, lead=0"),
            ([26, 26, 13, 8], "body=1, lead=2"),
            ([26, 13, np.nan, 7], "non-finite"),
            ([[26], [13], [13], [7]], "per vertex"),
        ]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, why):
                check(field)


class ClothSupports(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "bin"
        (self.folder / "param").mkdir(parents=True)
        (self.root / "output").mkdir()
        self.info = self.root / "info.toml"
        self.info.write_text("""[count]
vert = 5
tri = 2
pin_block = 2
[pin-0]
pin = 1
pull = 0.0
operation_count = 0
[pin-1]
pin = 2
pull = 15.0
operation_count = 1
[pin-1-op-0]
type = "move_to"
t_end = 0.3
""")
        (self.root / "param.toml").write_text("[param]\nframes = 8\nfps = 10\n")
        self.paper = self.root / "paper.npz"
        self.sheet = self.root / "map.html"
        self.uv = np.array([[0., 0.], [.3, 0.], [0., .6], [.3, .6]])
        self.f = np.array([[0, 1, 2], [1, 3, 2]])
        self.xyz = np.column_stack((self.uv, np.ones(4)))
        self.save(self.uv)
        # The collider sits between cloth vertices. The exported indices differ.
        order = np.array([3, 0, 4, 2])
        posed = np.zeros((5, 3))
        posed[order] = self.xyz
        posed.astype("<f8").tofile(self.folder / "vert.bin")
        order[self.f].astype("<u8").tofile(self.folder / "tri.bin")
        np.array([1, 0, 1, 1, 1], "<u4").tofile(self.folder / "object_vert.bin")
        self.uv[self.f].astype("<f4").tofile(self.folder / "uv.bin")
        np.array([50, 2], "<f4").tofile(self.folder / "param/tri-bend.bin")
        np.array([1], "<u8").tofile(self.folder / "pin-ind-0.bin")
        np.array([0, 3], "<u8").tofile(self.folder / "pin-ind-1.bin")
        posed[[0, 3]].astype("<f8").tofile(self.folder / "pin-1-op-0.bin")
        for i in (4, 5, 6, 8):
            posed[[0, 3], 2] = 1 + i / 1000
            posed.astype("<f4").tofile(self.root / f"output/vert_{i}.bin")

    def save(self, uv):
        np.savez(self.paper, p=self.xyz, f=self.f, g=["a<b"]*4, uv=uv)

    def test_target_stop_is_not_release(self):
        result = audit(self.root, self.paper, self.sheet)
        pin, = result["pins"]
        self.assertIsNone(pin["release_s"])
        self.assertEqual(pin["distance_to_destination_mm"][0]["median"], 8)
        panel, = result["panels"]
        self.assertEqual(panel["pins"]["pin-1"]["uv_mm"], [[0, 0], [300, 0]])
        self.assertEqual(panel["fields"]["tri-bend"]["peak_centres_mm"], [[100, 200]]*2)
        html = self.sheet.read_text(encoding="utf-8")
        self.assertIn("a&lt;b", html)
        self.assertIn("no release scheduled", html)
        self.assertEqual(html.count("<circle"), 2)
        with self.assertRaises(FileExistsError):
            audit(self.root, self.paper, self.sheet)

    def test_release_and_partial_outputs(self):
        self.info.write_text(self.info.read_text().replace("pull = 15", "unpin_time = 0.45\npull = 15"))
        (self.root / "output/vert_8.bin").unlink()
        report = audit(self.root, self.paper)
        self.assertIsNone(report["saved_final_frame"])
        pin, = report["pins"]
        self.assertEqual(pin["release_s"], .45)
        self.assertEqual([v["median"] for v in pin["distance_to_destination_mm"]], [4, 5, 6])

    def test_wrong_material_map(self):
        self.save(self.uv * 2)
        with self.assertRaisesRegex(ValueError, "one matching"):
            audit(self.root, self.paper, self.sheet)
        self.assertFalse(self.sheet.exists())

    def test_wrong_mesh_with_same_size(self):
        self.xyz[0, 1] += .001
        self.save(self.uv)
        with self.assertRaisesRegex(ValueError, "one matching"):
            audit(self.root, self.paper)

    def test_invalid_pin(self):
        np.array([0, 5], "<u8").tofile(self.folder / "pin-ind-1.bin")
        with self.assertRaisesRegex(ValueError, "Invalid indices"):
            audit(self.root, self.paper)

    def test_short_bend_field(self):
        np.array([2], "<f4").tofile(self.folder / "param/tri-bend.bin")
        with self.assertRaisesRegex(ValueError, "Unexpected size"):
            audit(self.root, self.paper)


if __name__ == "__main__":
    unittest.main()
