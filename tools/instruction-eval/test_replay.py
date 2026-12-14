"""Run from the repo root with python3 -IB -m unittest discover -s tools/instruction-eval."""

import copy
import json
from pathlib import Path
import unittest

import replay


SMOKE = Path(__file__).with_name("smoke.json").read_bytes()


class ReplayTests(unittest.TestCase):
    def test_offline_smoke(self):
        data = json.loads(SMOKE)
        case = data["cases"][0]
        case["candidate"]["output"] = "file:///private {{unsafe}}\n\u2603"
        case["source"] = "private source"
        report = replay.compare(json.dumps(data).encode())
        self.assertEqual(report["mechanics"],
                         {"inference": False, "provider": "echo", "verifiedReplies": 4})
        drafted, claimed, holdout = report["suppliedLabelComparisons"]
        self.assertEqual(drafted["regressions"], ["draft-only"])
        self.assertEqual(claimed["improvements"], ["draft-only"])
        self.assertFalse(claimed["expected"])
        self.assertEqual(holdout["split"], "holdout")
        self.assertEqual(holdout["bothMatched"], ["no-action"])
        for private in ("file:///private", case["source"], case["baseline"]["evidence"]):
            self.assertNotIn(private, json.dumps(report, ensure_ascii=False))

    def test_missing_and_invalid_data(self):
        for mutate in (
            lambda d, c: d.update(cases=[]),
            lambda d, c: d["variants"]["baseline"].update(promptHash="A" * 64),
            lambda d, c: d["variants"]["baseline"].update(promptHash="b" * 64),
            lambda d, c: d["variants"]["candidate"].update(model=""),
            lambda d, c: d["variants"]["candidate"].update(model="synthetic-a"),
            lambda d, c: d["variants"]["candidate"].update(model=" synthetic-a"),
            lambda d, c: d["cases"].append(c),
            lambda d, c: c.update(split="test"),
            lambda d, c: c.update(source=" "),
            lambda d, c: c.update(expected={}),
            lambda d, c: c["expected"].update(drafted=1),
            lambda d, c: c.pop("candidate"),
            lambda d, c: c["baseline"].update(output=" "),
            lambda d, c: c["candidate"].update(evidence=""),
            lambda d, c: c["candidate"].update(output=["one", "two"]),
            lambda d, c: c["candidate"]["observed"].pop("drafted"),
            lambda d, c: c["baseline"]["observed"].update(extra=False),
            lambda d, c: c["baseline"]["observed"].update(drafted="true"),
        ):
            data = json.loads(SMOKE)
            mutate(data, data["cases"][0])
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(replay.Invalid):
                replay.parse(json.dumps(data))

    def test_duplicate_json_key(self):
        with self.assertRaisesRegex(replay.Invalid, "duplicate"):
            replay.parse(SMOKE.replace(b'"drafted": true', b'"drafted": false, "drafted": true', 1))

    def test_labels_do_not_reach_prompt(self):
        cases = json.loads(SMOKE)["cases"]
        before = replay.make_tests(cases)
        cases[0]["expected"]["drafted"] = False
        cases[0]["baseline"]["observed"]["drafted"] = False
        after = replay.make_tests(cases)
        self.assertNotEqual(before[0]["metadata"], after[0]["metadata"])
        self.assertEqual(before[0]["vars"], after[0]["vars"])
        self.assertEqual(before[0]["assert"], after[0]["assert"])
        self.assertEqual(len({t["vars"]["artifact"] for t in before}), 4)

    def test_invalid_promptfoo_results(self):
        tests = replay.make_tests(json.loads(SMOKE)["cases"][1:])
        rows = []
        for i, test in enumerate(tests):
            frame = test["vars"]["artifact"]
            parts = [{"assertion": check, "pass": True, "reason": "label comparison"}
                     for check in test["assert"]]
            rows.append({"testIdx": i, "provider": {"id": "echo"}, "prompt": {"raw": frame},
                         "response": {"output": frame}, "success": True,
                         "gradingResult": {"componentResults": parts}})
        self.assertEqual(replay.verify(tests, rows[::-1]), {0: [True], 1: [True]})
        for mutate in (
            lambda r: r.pop(),
            lambda r: r[1].update(testIdx=0),
            lambda r: r[1]["provider"].update(id="other"),
            lambda r: r[0]["response"].update(output="changed"),
            lambda r: r[1]["gradingResult"]["componentResults"].pop(),
            lambda r: r[1]["gradingResult"]["componentResults"][1].update(reason="error"),
            lambda r: r[1]["gradingResult"]["componentResults"][1].update({"pass": False}),
        ):
            bad = copy.deepcopy(rows)
            mutate(bad)
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(replay.Invalid):
                replay.verify(tests, bad)

    def test_grouping_for_instruction_change(self):
        data = json.loads(SMOKE)
        data["variants"]["candidate"].update(model="synthetic-a", promptHash="b" * 64)
        for i, change in enumerate(({}, {"job": "chat"}, {"role": "reviewer"},
                                    {"split": "dev"}, {"expected": {"claimedSend": True}})):
            case = copy.deepcopy(data["cases"][1])
            case.update(id=str(i), **change)
            data["cases"].append(case)
        cases = replay.parse(json.dumps(data))["cases"]
        groups = replay.summarize(cases, {i: [False, False] for i in range(2 * len(cases))})
        self.assertEqual(len(groups), 6)
        self.assertEqual(groups[2]["pairs"], 2)
        self.assertEqual(groups[2]["bothMissed"], ["no-action", "0"])
        self.assertEqual(groups[-1]["bothMissed"], ["4"])
