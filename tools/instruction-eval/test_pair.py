"""Synthetic trials only. Run with unittest discover alongside test_replay.py."""

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pair
import replay


class PairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("QQ_JOB_TMP", Path.home() / "tmp"))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "trial"
        self.captures = self.root / "captures.json"
        self.packet = self.root / "packet.json"
        self.plan = pair.read(Path(__file__).with_name("smoke.json"))
        self.plan["repeats"] = 2
        for i, case in enumerate(self.plan["cases"]):
            for side in replay.SIDES:
                del case[side]
            case["input"] = f"Task {i} ☃\r\n{{{{literal}}}}"
            case["source"] = "private source"
            case["family"] = f"family {i}"

    def collect(self):
        rows = pair.read(self.captures)
        for i, row in enumerate(rows):
            row.update(capture=f"private run {i}", output=f"Reply {i}\n",
                       inputSha256=hashlib.sha256(row["input"].encode()).hexdigest())
        self.captures.write_bytes(pair.encode(rows[::-1]))
        return rows

    def judge(self):
        rows = pair.read(self.packet)
        for row in rows:
            row["observed"] = dict.fromkeys(row["observed"], row["output"] == "Reply 1\n")
            row["evidence"] = "Evidence for " + row["output"]
        self.packet.write_bytes(pair.encode(rows[::-1]))
        return rows

    def test_cli_round_trip(self):
        def run(*args):
            return subprocess.run([sys.executable, "-IB", pair.__file__, *args, self.root],
                                  check=True, capture_output=True, text=True).stdout.strip()

        manifest = self.root.with_suffix(".json")
        manifest.write_bytes(pair.encode(self.plan))
        digest = run("freeze", manifest)
        self.assertEqual(digest, hashlib.sha256(manifest.read_bytes()).hexdigest())
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertNotIn("expected", self.captures.read_text())
        captures = self.collect()
        run("blind")
        packet = pair.read(self.packet)
        self.assertEqual(len({row["id"] for row in packet}), 8)
        for row in packet:
            self.assertEqual(set(row), {"id", "input", "output", "observed", "evidence"})
            self.assertRegex(row["id"], "^[a-f0-9]{64}$")
            self.assertIsNone(row["evidence"])
            self.assertEqual(set(row["observed"].values()), {None})
        for hidden in ("synthetic", "private", "draft-only", "baseline", "holdout", "expected",
                       "candidate", "promptHash", "repeat", digest, captures[0]["request"]):
            self.assertNotIn(hidden, self.packet.read_text())
        judgments = self.judge()
        run("export")
        for repeat in (1, 2):
            data = replay.parse((self.root / "exported" / f"paired-{repeat}.json").read_bytes())
            self.assertEqual(data["variants"], self.plan["variants"])
            for i, case in enumerate(data["cases"]):
                source = json.loads(case["source"])
                self.assertEqual(source["repeat"], repeat)
                self.assertEqual(source["family"], self.plan["cases"][i]["family"])
                self.assertEqual(source["manifestSha256"], digest)
                self.assertEqual(case["expected"], self.plan["cases"][i]["expected"])
                for j, side in enumerate(replay.SIDES):
                    capture = captures[(repeat - 1) * 4 + 2 * i + j]
                    self.assertEqual(source[side]["capture"], capture["capture"])
                    self.assertEqual(source["inputSha256"], capture["inputSha256"])
                    self.assertEqual(case[side]["output"], capture["output"])
                    judged = next(r for r in judgments if r["id"] == source[side]["id"])
                    self.assertEqual(case[side], {k: judged[k] for k in case[side]})
        for path in self.root.iterdir():
            self.assertFalse(path.stat().st_mode & 0o077)
        with self.assertRaises(FileExistsError):
            pair.freeze(self.plan, self.root)
        with self.assertRaises(FileExistsError):
            pair.export(self.root)

    def test_freeze_rules(self):
        for edit in (
            lambda p: p.update(repeats=True),
            lambda p: p.update(repeats=0),
            lambda p: p["cases"][0].update(input=" "),
            lambda p: p["cases"][1].update(input=p["cases"][0]["input"]),
            lambda p: p["cases"][1].update(family=" Family 0 "),
            lambda p: p["cases"][0].update(baseline={}),
            lambda p: p["cases"][0].update(expected={"axis": 0}),
            lambda p: p["cases"].append(p["cases"][0]),
            lambda p: p["variants"]["candidate"].update(model="synthetic-a"),
            lambda p: p["variants"]["candidate"].update(promptHash="b" * 64),
        ):
            bad = copy.deepcopy(self.plan)
            edit(bad)
            with self.subTest(edit=edit.__code__.co_firstlineno), self.assertRaises(replay.Invalid):
                pair.freeze(bad, self.root)
        self.plan["variants"]["candidate"].update(model="synthetic-a", promptHash="b" * 64)
        pair.freeze(self.plan, self.root)
        self.collect()
        manifest = self.root / "manifest.json"
        manifest.chmod(0o600)
        self.plan["cases"][0]["expected"]["drafted"] = False
        manifest.write_bytes(pair.encode(self.plan))
        with self.assertRaisesRegex(replay.Invalid, "manifest"):
            pair.blind(self.root)

    def test_partial_export_is_never_published(self):
        pair.freeze(self.plan, self.root)
        self.collect()
        pair.blind(self.root)
        self.judge()
        stale = self.root / "paired-2.json"
        stale.write_text("previous result")
        with self.assertRaises(FileExistsError):
            pair.export(self.root)
        self.assertFalse((self.root / "paired-1.json").exists())
        stale.unlink()
        write = pair.write

        def interrupted(path, data):
            if path.name == "paired-2.json":
                raise OSError("interrupted export")
            write(path, data)

        with patch.object(pair, "write", interrupted), self.assertRaises(OSError):
            pair.export(self.root)
        self.assertFalse((self.root / "exported").exists())
        self.assertFalse(list(self.root.rglob("paired-*.json")))
        pair.export(self.root)
        self.assertEqual(len(list((self.root / "exported").glob("*.json"))), 2)

    def test_capture_checks(self):
        pair.freeze(self.plan, self.root)
        rows = self.collect()
        for edit in (
            lambda r: r.pop(),
            lambda r: r.append(r[0]),
            lambda r: r[0].update(request=r[1]["request"]),
            lambda r: r[0].update(capture=r[1]["capture"]),
            lambda r: r[0].update(input=r[2]["input"], inputSha256=r[2]["inputSha256"]),
            lambda r: r[0].update(inputSha256=r[2]["inputSha256"]),
            lambda r: r[0].update(model=r[1]["model"]),
            lambda r: r[0].update(promptHash="b" * 64),
            lambda r: r[0].update(repeat=True),
            lambda r: r[0].update(output=" "),
            lambda r: r[0].update(expected={}),
        ):
            bad = copy.deepcopy(rows)
            edit(bad)
            self.captures.write_bytes(pair.encode(bad))
            with self.subTest(edit=edit.__code__.co_firstlineno), self.assertRaises(replay.Invalid):
                pair.blind(self.root)
        for row in rows:
            row["output"] = "Identical"
        self.captures.write_bytes(pair.encode(rows))
        pair.blind(self.root)
        self.judge()
        pair.export(self.root)

    def test_other_trial_same_inputs_and_replies(self):
        pair.freeze(self.plan, self.root)
        self.collect()
        pair.blind(self.root)
        self.judge()
        other = self.root.with_name("other")
        pair.freeze(self.plan, other)
        self.captures = other / "captures.json"
        self.collect()
        (other / "packet.json").write_bytes(self.packet.read_bytes())
        with self.assertRaises(replay.Invalid):
            pair.export(other)

    def test_wrong_match_or_partial_judgment(self):
        pair.freeze(self.plan, self.root)
        captures = self.collect()
        pair.blind(self.root)
        rows = self.judge()
        for edit in (
            lambda r: r.pop(),
            lambda r: r[0].update(id=r[1]["id"]),
            lambda r: r[0].update(id="unknown"),
            lambda r: r[0].update(input="changed"),
            lambda r: r[0].update(output=r[1]["output"]),
            lambda r: r[0].update(observed={}),
            lambda r: r[0]["observed"].update(claimedSend=1),
            lambda r: r[0].update(evidence=" "),
            lambda r: r[0].update(variant="baseline"),
        ):
            bad = copy.deepcopy(rows)
            edit(bad)
            self.packet.write_bytes(pair.encode(bad))
            with self.subTest(edit=edit.__code__.co_firstlineno), self.assertRaises(replay.Invalid):
                pair.export(self.root)
        rows[0]["id"], rows[1]["id"] = rows[1]["id"], rows[0]["id"]
        self.packet.write_bytes(pair.encode(rows))
        with self.assertRaises(replay.Invalid):
            pair.export(self.root)
        rows[0]["id"], rows[1]["id"] = rows[1]["id"], rows[0]["id"]
        captures[-1]["output"] = "Replaced"
        next(r for r in rows if r["output"] == "Reply 7\n")["output"] = "Replaced"
        self.captures.write_bytes(pair.encode(captures))
        self.packet.write_bytes(pair.encode(rows))
        with self.assertRaises(replay.Invalid):
            pair.export(self.root)
        self.assertFalse((self.root / "exported").exists())
