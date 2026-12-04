"""Regression coverage for private seat routing and recoverable case intake."""
import importlib.util
import json
from pathlib import Path
import sqlite3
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
        self.config = {"environmentId": "here", "inbox": {"threadId": "qq", "environmentId": "here"},
                       "seats": {"a": [{"scope": "Review", "path": str(self.doc), "start": "start",
                                        "end": "end"}], "b": [], "qq": []}}
        folder = self.home / "workflow-support"
        folder.mkdir()
        (folder / "registry.json").write_text(json.dumps(self.config))
        self.db = sqlite3.connect(data / "statev2.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE orchestration_v2_projection_threads(thread_id,deleted_at,payload_json);
            CREATE TABLE orchestration_v2_projection_provider_threads(thread_id,payload_json);
            CREATE TABLE orchestration_v2_projection_messages(thread_id,message_id,role,created_at,payload_json);
        """)
        for child, rel in (("child","subagent"), ("other","fork")):
            self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,NULL,?)",
                            (child,json.dumps({"lineage":{"parentThreadId":"a","relationshipToParent":rel}})))
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('child',?)",
                        (json.dumps({"nativeThreadRef":{"nativeId":"native","strength":"strong"}}),))
        self.db.commit()

    def test_routing_refresh_and_loss(self):
        text = support.render(self.home, session="native")
        self.assertIn("current rule", text)
        self.assertNotIn("private history", text)
        for thread in ("b","other","unknown"):
            self.assertEqual("", support.render(self.home, thread))
        with self.assertRaises(ValueError):
            support.render(self.home, "b", "native")
        self.doc.write_text("start\nrevised\nend")
        self.assertIn("revised", support.render(self.home, "child"))
        self.doc.unlink()
        self.assertIn("decision unavailable", support.render(self.home, "child"))

    def test_first_prompt_update_and_compaction(self):
        event = {"session_id": "native", "hook_event_name": "UserPromptSubmit"}
        self.assertIn("current rule", support.hook_context(self.home, None, event))
        self.assertEqual("", support.hook_context(self.home, None, event))
        self.doc.write_text("start\nrevised\nend")
        self.assertIn("revised", support.hook_context(self.home, None, event))
        for source in ("resume", "compact"):
            self.assertIn("revised", support.hook_context(self.home, None,
                          {**event, "hook_event_name": "SessionStart", "source": source}))
            self.assertEqual("", support.hook_context(self.home, None, event))

    def test_case_recovery(self):
        for i, txt in enumerate(("ordinary conversation","[workflow case] example")):
            self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('qq',?,'user',1,?)",
                            (str(i),json.dumps({"text":txt})))
        self.db.commit()
        self.assertEqual(support.inbox_rows(self.home,self.config,self.db),
                         [("1","[workflow case] example",None)])
        self.assertIn("1 open", support.render(self.home, "qq", inbox_summary=True))


if __name__ == "__main__":
    unittest.main()
