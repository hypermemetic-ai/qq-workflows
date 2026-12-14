import contextlib
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import reaction_window


class ReactionWindowTests(unittest.TestCase):
    def rows(self, *options, last=52):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            reaction_window.main(["--game", "120", "28", str(last),
                                  "--reference", "60", "14", "29", *options])
        return out.getvalue().splitlines()[1:]

    def test_gross_by_default(self):
        self.assertEqual(self.rows(), ["impact, gross | 200.00 | 250.00 | 50.00"])

    def test_both_cues_and_both_delays(self):
        self.assertEqual(self.rows("--early-ms", "100", "--delay-ms", "42", "60"), [
            "impact, gross | 200.00 | 250.00 | 50.00",
            "impact, modeled (-42, -60) | 158.00 | 190.00 | 32.00",
            "100 ms before impact, gross | 300.00 | 350.00 | 50.00",
            "100 ms before impact, modeled (-42, -60) | 258.00 | 290.00 | 32.00",
        ])

    def test_earlier_trial_from_recognition(self):
        rows = self.rows("--early-ms", str(17 * 1000 / 120), "--delay-ms", "42", "42", last=40)
        self.assertIn("241.67 | 391.67 | 150.00", rows[2])
        self.assertIn("199.67 | 349.67 | 150.00", rows[3])

    def test_before_impact_is_signed(self):
        self.assertIn("-8.33 | 250.00 | 258.33", self.rows(last=27)[0])

    def test_refuses_one_sided_delay_and_bad_inputs(self):
        for args in [("--delay-ms", "42"), ("--delay-ms", "42", "nan"),
                     ("--early-ms", "-1"), ("--game", "0", "1", "3")]:
            with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                self.rows(*args)
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
