"""Regression coverage for Pi registrations and recoverable case intake."""
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

path = Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect/scripts/workflow_support.py"
spec = importlib.util.spec_from_file_location("workflow_support", path)
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


class Support(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        data = self.home / "userdata"
        data.mkdir()
        (data / "environment-id").write_text("here")
        self.doc = self.home / "decisions"
        self.doc.write_text("private history\nstart\ncurrent rule\nend\nother seat")
        self.config = {"environmentId": "here", "inbox": {"threadId": "qq", "environmentId": "here"}}
        folder = self.home / "workflow-support"
        folder.mkdir()
        (folder / "registry.json").write_text(json.dumps(self.config))
        self.db = sqlite3.connect(data / "statev2.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE orchestration_v2_projection_messages(thread_id,message_id,role,created_at,payload_json)")
        self.db.commit()

    def test_case_recovery(self):
        for i, txt in enumerate(("ordinary conversation","[workflow case] example")):
            self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('qq',?,'user',1,?)",
                            (str(i),json.dumps({"text":txt})))
        self.db.commit()
        self.assertEqual(support.inbox_rows(self.home,self.config,self.db),
                         [("1","[workflow case] example",None)])

    def test_historical_retries_retain_one_id_and_disposition(self):
        key = "advisor-" + "a" * 64
        report = f"[workflow case] Astra advisor {key}\nTopic: Past finding"
        payload = json.dumps(dict(text=report, creationSource="mcp", createdBy="agent"))
        self.db.executemany("INSERT INTO orchestration_v2_projection_messages VALUES ('qq',?,'user',1,?)",
                            [(mid, payload) for mid in ("first", "retry")])
        self.db.commit()
        self.assertEqual(support.cases(self.home, self.config, self.db), [(key, report)])
        result = self.cli("close", "--case", key, "--outcome", "non-method")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(support.open_cases(self.home, self.config, self.db), [])
        [(saved, body, disposition)] = support.inbox_rows(self.home, self.config, self.db)
        self.assertEqual((saved, body), (key, report))
        self.assertIn("Finding on the reported case", disposition)

    def add_case(self, key):
        self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('qq',?,'user',1,?)",
                        (key, json.dumps({"text": "[workflow case] " + key})))
        self.db.commit()

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(path), *args], input="Finding on the reported case",
                              env={**os.environ, "T3CODE_HOME": str(self.home), "T3CODE_THREAD_ID": "qq"},
                              text=True, capture_output=True)

    def test_open_cases_are_available_on_request_after_a_batch_close(self):
        self.add_case("old")
        self.add_case("batch")
        with closing(support.dispositions(self.home)) as journal, journal:
            journal.execute("CREATE TABLE dispositions(id TEXT PRIMARY KEY, finding TEXT NOT NULL)")
            journal.execute("INSERT INTO dispositions VALUES ('batch','private verdict')")
            journal.execute("CREATE TABLE advisor_inbox(inbox, id, report, received)")
            journal.executemany("INSERT INTO advisor_inbox VALUES ('qq',?,?,?)",
                                [('batch', 'retry', 2), ('later', 'private details', 3)])
        self.assertEqual([c["id"] for c in support.open_cases(self.home, self.config, self.db)], ["old", "later"])

    def test_an_end_anchor_may_wrap_across_lines(self):
        self.doc.write_text("before\nstart of the rule\n  and are never how the owner is asked to\n  judge.\nafter")
        source = {"scope": "Review", "path": str(self.doc), "start": "start of the rule",
                  "end": "are never how the owner is asked to judge."}
        text = support.passage(source)
        self.assertTrue(text.endswith("  judge."))
        self.assertNotIn("after", text)
        with self.assertRaisesRegex(ValueError, "missing end anchor"):
            support.passage({**source, "end": "never judged"})

    def test_operator_adoption_requires_referenced_evidence(self):
        for mechanism in ["non-hook", "other-host"]:
            self.add_case(mechanism)
            args = ["close", "--case", mechanism, "--outcome", "adopted", "--trial", "file A", "caught",
                    "--operator", mechanism, "worker on laptop", "render rule"]
            self.assertNotEqual(self.cli(*args, "missing.md", "checked brief", "rule present").returncode, 0)
            self.assertNotEqual(self.cli(*args, str(self.doc), " ", "rule present").returncode, 0)
            result = self.cli(*args, str(self.doc), "worker receives a direct brief", "rule present")
            self.assertEqual(result.returncode, 0, result.stderr)
        for row in json.loads(self.cli("cases").stdout):
            self.assertIn("Operator-verified " + row["id"], row["disposition"])
            self.assertIn("worker receives a direct brief", row["disposition"])
            self.assertIn("rule present", row["disposition"])

    def test_linked_non_method_and_historical_dispositions(self):
        self.add_case("old")
        journal = sqlite3.connect(self.home / "workflow-support/cases.sqlite")
        self.addCleanup(journal.close)
        journal.execute("CREATE TABLE dispositions(id TEXT PRIMARY KEY, finding TEXT NOT NULL)")
        journal.execute("INSERT INTO dispositions VALUES ('old','Historical finding')")
        journal.commit()
        for outcome in ["duplicate", "supplementary"]:
            self.add_case(outcome)
            args = ["close", "--case", outcome, "--outcome", outcome]
            for related in [outcome, "missing"]:
                self.assertNotEqual(self.cli(*args, "--related-case", related).returncode, 0)
            result = self.cli(*args, "--related-case", "old")
            self.assertEqual(result.returncode, 0, result.stderr)
        self.add_case("new")
        self.assertNotEqual(self.cli("close", "--case", "new").returncode, 0)
        self.assertEqual(self.cli("close", "--case", "new", "--outcome", "non-method").returncode, 0)
        self.assertNotEqual(self.cli("close", "--case", "old", "--outcome", "non-method").returncode, 0)
        records = {row["id"]: row["disposition"] for row in json.loads(self.cli("cases").stdout)}
        self.assertEqual(records["old"], "Historical finding")
        self.assertIn("Outcome: non-method", records["new"])
        for outcome in ["supplementary", "duplicate"]:
            self.assertIn(f"Outcome: {outcome}", records[outcome])
            self.assertIn("Related case: old", records[outcome])


if __name__ == "__main__":
    unittest.main()
