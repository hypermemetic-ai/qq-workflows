"""Offline regression tests for linked punches in played rows."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from strike_link import largest_lag, trace


def replay(reach, seat=1, arm="r", contacts=(1, 4), stop=False):
    # Opposite seats on the y axis, away from the world origin.
    sign = 1 if seat == 1 else -1
    other = "l" if arm == "r" else "r"
    rows = []
    for i, length in enumerate(reach):
        def point(offset, z=1.2):
            return [2, 3 + sign*offset, z]
        s = i*.1
        joints = {
            "pelvis": point(0, .9), f"fist_{other}": point(.6 - s),
            f"upper_arm_{arm}": point(s), f"forearm_{arm}": point(s, .9),
            f"hand_{arm}": point(s + .25, .9), f"fist_{arm}": point(s + length, 1.3),
        }
        rows.append({
            "tick": 60+i,
            "a": {"place": [2, 3], "joints": joints,
                  "action": "Jab" if stop or i <= 1 else "Cross"},
            "b": {"place": [2, 3+sign], "action": "Hitstun",
                  "at": 0 if i in contacts else 1},
        })
    return dict(format="three-sen-motion 1", kind="game", hz=120, press=61,
                player=seat, rows=rows)


class LinkTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.play = Path(folder.name) / "continue.json"
        self.stop = Path(folder.name) / "stop.json"
        self.old = [.3, .3, .25, .18, .5, .2]
        self.new = [.3, .3, .32, .33, .5, .2]

    def test_same_beats_and_target_different_exchange(self):
        for seat, arm in [(1, "r"), (2, "l")]:
            self.stop.write_text(json.dumps(replay([.3]*6, seat, arm, (1,), True)))
            results = []
            for reach in (self.old, self.new):
                self.play.write_text(json.dumps(replay(reach, seat, arm)))
                lines, branch = trace(self.play, arm, 1, 4, 5, self.stop)
                self.assertEqual(branch, 2)
                self.assertEqual(lines[2][:3], (3, 63, "Cross"))
                self.assertEqual([round(x) for x in lines[3][3:]],
                                 [200, 400, 500, 90, 100, 1200, 400, 300])
                results.append(largest_lag(lines, 4))
            self.assertEqual(results[0][1:], (1, 3))
            self.assertAlmostEqual(results[0][0], 120.)
            self.assertIsNone(results[1])  # Ignore the withdrawal after contact.

    def test_compare_only_matched_stops(self):
        self.play.write_text(json.dumps(replay(self.old)))
        for other in (replay(self.new, seat=2), replay(self.old),
                      replay([.1]*6, contacts=(1,), stop=True),
                      replay(self.new, contacts=(1,))):
            self.stop.write_text(json.dumps(other))
            with self.assertRaisesRegex(ValueError, "stop"):
                trace(self.play, "r", 1, 4, 5, self.stop)

    def test_contacts_and_explicit_marks(self):
        for hits in ((1, 2, 4), (1,), ()):
            self.play.write_text(json.dumps(replay(self.old, contacts=hits)))
            with self.assertRaisesRegex(ValueError, "adjacent contacts"):
                trace(self.play, "r", 1, 4, 5)
        self.assertEqual(len(trace(self.play, "r", 1, 4, 5, marks=True)[0]), 5)
        with self.assertRaisesRegex(ValueError, "no change"):
            trace(self.play, "r", 3, 4, 5, self.play, marks=True)

    def test_clock_and_invalid_data(self):
        for key, value in (("hz", 60), ("press", 59), ("kind", "posed")):
            self.play.write_text(json.dumps({**replay(self.old), key: value}))
            with self.assertRaises(ValueError):
                trace(self.play, "r", 1, 4, 5)
        data = replay(self.old)
        data["rows"][3]["tick"] += 1
        self.play.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "contiguous"):
            trace(self.play, "r", 1, 4, 5)


if __name__ == "__main__":
    unittest.main()
