"""Check the 120-to-60 export at first touch and over a held picture."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from contact_cut import check_selection, plan


class ContactCut(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.cam = Path(root.name) / "movie.cam"
        self.record(range(1, 267))

    def record(self, ticks, fps=120):
        self.cam.write_text("tick extra clock_ns\n0 x 0\n" + "".join(
            f"{g} x {23_000_000 + j * 1_000_000_000 // fps}\n" for j, g in enumerate(ticks)))

    def test_even_and_odd_starts(self):
        for start, ticks in [(18, [80, 96, 135]), (23, [85, 101, 140])]:
            for i in range(3):
                cut = plan(self.cam, start, 118, ticks, focus=ticks[i])
                self.assertEqual(cut["omitted"], ticks[:2] if i == 2 else ticks[2:])
                self.assertEqual(cut["events"][i]["shown_tick"], ticks[i])
                self.assertEqual([e["marker"] for e in cut["events"]],
                                 [None, None, 58] if i == 2 else [30, 38, None])
                self.assertEqual([e["event60"] for e in cut["events"]], [30.5, 38.5, 58])
                first, second, third = cut["events"]
                self.assertEqual([e["picture"] for e in cut["events"]],
                                 [31, 39, 58] if i == 2 else [30, 38, 58])
                self.assertEqual(first["picture_minus_event_ms"], 8.333 if i == 2 else -8.333)
                self.assertEqual(second["late120"], int(i == 2))
                self.assertEqual(third["late120"], int(i != 2))

    def test_no_splice(self):
        cut = plan(self.cam, 18, 118, [80, 96, 135], phase=0)
        indices = list(range(18, 254, 2))
        check_selection(cut, indices)
        for invalid in (indices[:-1], indices + [254], range(19, 255, 2)):
            with self.assertRaises(ValueError):
                check_selection(cut, invalid)
        indices[31] -= 1
        indices[39] -= 1
        with self.assertRaises(ValueError):
            check_selection(cut, indices)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_filter_selects_the_reported_pictures(self):
        # Each 2x2 frame carries its own raw video index. Start on both parities.
        raw = b"".join(bytes([i]) * 4 for i in range(256))
        for start, focus in [(18, 80), (23, 140)]:
            cut = plan(self.cam, start, 100, [80, 140], focus=focus)
            video = subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-f", "rawvideo",
                "-pix_fmt", "gray", "-s", "2x2", "-r", "120", "-i", "pipe:0",
                "-filter_threads", "1", "-vf", cut["filter"], "-r", "60",
                "-threads", "1", "-f", "rawvideo", "pipe:1",
            ], input=raw, capture_output=True, check=True).stdout
            check_selection(cut, video[::4])
            for event in cut["events"]:
                self.assertEqual(video[4 * event["picture"]], event["source"])

    def test_repeated_tick_is_not_the_first_exposure(self):
        self.record([1, 2, 2, 3, 4, 5])
        cut = plan(self.cam, 0, 3, [2, 4], focus=4)
        self.assertEqual(cut["omitted"], [2])
        first, last = cut["events"]
        self.assertEqual((first["onset"], first["source"], first["shown_tick"]), (1, 2, 2))
        self.assertIsNone(first["marker"])
        self.assertEqual((last["onset"], last["picture"]), (4, 2))
        with self.assertRaises(ValueError):
            plan(self.cam, 2, 2, [2], phase=0)

    def test_missing_or_irregular_trace(self):
        for ticks, rate in [([1, 3], 120), ([1, 2, 1, 2], 120), ([1, 2], 60)]:
            self.record(ticks, rate)
            with self.assertRaises(ValueError):
                plan(self.cam, 0, 1, [1], phase=0)

    def test_invalid_events_and_boundaries(self):
        for ticks in ([], [0], [18], [255], [80, 80], [96, 80], [254]):
            with self.assertRaises(ValueError):
                plan(self.cam, 18, 118, ticks, phase=0)
        for options in ({}, {"focus": 79}, {"phase": 2}, {"focus": 80, "phase": 0}):
            with self.assertRaises(ValueError):
                plan(self.cam, 18, 118, [80], **options)
        self.assertEqual(plan(self.cam, 18, 118, [254], focus=254)["events"][0]["picture"], 117)
        with self.assertRaises(ValueError):
            plan(self.cam, 18, 125, [80], focus=80)


if __name__ == "__main__":
    unittest.main()
