import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from inventory import compare, inventory, unique


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.example = HERE / "example.json"
        self.data = json.loads(self.example.read_text(encoding="utf-8"))

    def measure(self):
        with patch.object(Path, "read_text", return_value=json.dumps(self.data)):
            return inventory(self.example)

    def test_duplicates_and_counts(self):
        result = inventory(self.example)
        self.assertEqual(result["repeated_injected_lines"], [
            dict(locations=[["guide", 1], ["reminder", 1]], words=9)])
        self.assertEqual(result["measured_by_delivery"]["injected"]["words"], 31)
        self.assertNotIn("words", result["layers"]["runtime"])

    def test_delta_excludes_changed_coverage(self):
        self.data["decisions"] = {}
        layers = self.data["layers"]
        layers["guide"]["file"] = "reminder.txt"
        layers["reminder"]["delivery"] = "on-demand"
        layers["review"] = dict(delivery="advisory", basis="captured", file="guide.txt")
        layers.pop("runtime")
        after = self.measure()
        self.assertEqual(after["repeated_injected_lines"], [])
        self.assertEqual(after["measured_by_delivery"]["advisory"]["words"], 15)
        result = compare(inventory(self.example), after)
        self.assertEqual(result["matched_delta_by_delivery"]["injected"]["words"], 1)
        self.assertEqual(set(result["excluded"]), {"review", "reminder", "runtime"})

    def test_scope(self):
        for key in ("task", "role", "stage"):
            other = dict(self.data, **{key: "different"})
            with self.assertRaisesRegex(ValueError, key):
                compare(self.data, other)

    def test_verified_empty_reminder(self):
        self.data["decisions"] = {}
        self.data["layers"].pop("guide")
        with patch.object(Path, "read_bytes", return_value=b""):
            self.assertEqual(self.measure()["measured_by_delivery"]["injected"]["words"], 0)
            self.data["layers"]["reminder"]["basis"] = "source"
            with self.assertRaisesRegex(ValueError, "empty source"):
                self.measure()

    def test_reject_conflicting_declarations(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            json.loads('{"decision":"approve","decision":"hold"}', object_pairs_hook=unique)
        self.data["layers"]["guide"]["missing"] = "absent"
        with self.assertRaisesRegex(ValueError, "guide"):
            self.measure()

    def test_bad_register(self):
        row = next(iter(self.data["decisions"].values()))
        original = row.copy()
        ref = row["evidence"][0]
        for change in [dict(kind="maybe"), dict(resolution=" "), dict(evidence=[ref, ref]),
                       dict(evidence=[ref, [ref[0], ref[1][:-1]]]),
                       dict(evidence=[ref, ["runtime", "missing"]]),
                       dict(evidence=[ref, ["guide", "stale quote"]])]:
            row.update(original, **change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Who receives"):
                self.measure()


if __name__ == "__main__":
    unittest.main()
