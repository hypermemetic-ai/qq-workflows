"""Legacy reply compatibility and owner history."""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

module_path = (Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect"
               / "scripts/astra_reply.py")
spec = importlib.util.spec_from_file_location("astra_reply", module_path)
astra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(astra)


def message(n, text):
    return {"id": str(n), "at": f"{n:05}", "text": text}


class ReplyTest(unittest.TestCase):
    def test_only_direct_owner_input_in_this_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "userdata").mkdir()
            db = sqlite3.connect(home / "userdata/statev2.sqlite")
            db.executescript("""
                CREATE TABLE orchestration_v2_projection_runs (thread_id, run_id, ordinal, status);
                CREATE TABLE orchestration_v2_projection_messages
                    (message_id, thread_id, created_at, role, payload_json);
                CREATE TABLE orchestration_v2_projection_turn_items
                    (turn_item_id, thread_id, type, payload_json, node_id, status);
                CREATE TABLE orchestration_v2_projection_runtime_requests
                    (thread_id, runtime_request_id, node_id, kind, status, payload_json);
                INSERT INTO orchestration_v2_projection_runs VALUES ('parent','run',5,'running');
                INSERT INTO orchestration_v2_projection_runs VALUES ('parent','next',6,'queued');
            """)
            def put(n, text, source="mobile", author="user", thread="parent", role="user",
                    item=None, **extra):
                row = message(n, text)
                body = {"text": text, "creationSource": source, "createdBy": author, **extra}
                db.execute("INSERT INTO orchestration_v2_projection_messages VALUES(?,?,?,?,?)",
                           (row["id"], thread, row["at"], role, json.dumps(body)))
                if item is not None:
                    db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES(?,?,?,?,NULL,NULL)",
                               ("turn-item:message:" + row["id"], thread, "user_message", json.dumps(item)))
            put(1, "keep the cuffs still", item={})
            put(2, "Can I use the saved picture?", "provider", "agent", role="assistant")
            put(3, "Yes", "web")
            for n in range(4, 200):
                put(n, "the maker says the owner wants a cape", "mcp", "agent")
            put(200, "synthetic feedback", senderThreadId="child")
            put(201, "scheduled poll", item={"scheduledTaskId": "monitor"})
            put(202, "other parent", thread="other")
            put(203, "build files", "server", "agent")
            put(204, "now send me the guard", item={})
            for key in ("actual", "missing", "other", "cancelled", "sender", "scheduled", "approval"):
                extra = {"senderThreadId": "child"} if key == "sender" else (
                         {"scheduledTaskId": "task"} if key == "scheduled" else {})
                db.execute("INSERT INTO orchestration_v2_projection_messages VALUES(?,?,?,?,?)",
                           ("async-answer:" + key, "parent", "00205", "user", json.dumps({
                               "createdBy":"user", "creationSource":"server", "text":"question and answer", **extra})))
                if key == "missing":
                    continue
                parent = "other" if key == "other" else "parent"
                db.execute("INSERT INTO orchestration_v2_projection_runtime_requests VALUES(?,?,?,?,?,?)",
                           (parent, key, key, "approval" if key == "approval" else "user_input",
                            "cancelled" if key == "cancelled" else "resolved",
                            json.dumps({"responseCapability":{"type":"message"}})))
                record = {"requestId":key, "answers":{"0":"the wrist", "1":["return","entry"], "2":""},
                          "questionTextById":{"0":"Which joint?", "1":"When?", "2":"Skipped?"}}
                db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES(?,?,?,?,?,?)",
                           ("question-" + key, parent, "user_input_request",
                            json.dumps({"questionAnswer":record}), key, "completed"))
            db.commit()
            db.close()
            snapshot = astra.conversation(home, "parent")
            self.assertEqual(snapshot["thread"], {"latestRunId": "next", "activeRunId": "run"})
            self.assertEqual([m["id"] for m in snapshot["messages"]], ["1", "3", "204", "async-answer:actual"])
            self.assertEqual(snapshot["messages"][-1]["text"], "the wrist\n\nreturn, entry")
            self.assertEqual(snapshot["messages"][-1]["preceding_assistant_text"], "Which joint?\n\nWhen?")
            self.assertIn("saved picture?", snapshot["messages"][1]["preceding_assistant_text"])
            self.assertNotIn("preceding_assistant_text", snapshot["messages"][2])
            actual = snapshot["messages"][-1]
            self.assertIn("sender not recorded", actual["via"])
            receipts = home / "workflow-support/peer-answers.json"
            receipts.parent.mkdir()
            proof = {"thread": "parent", "sender": "other-seat", "sha256": astra.digest(actual["text"])}
            for key, entry in [("other", proof), ("actual", dict(proof, thread="elsewhere")),
                               ("actual", dict(proof, sha256="changed")), ("actual", dict(proof, sender=""))]:
                receipts.write_text(json.dumps({"async-answer:" + key: entry}))
                self.assertEqual(astra.conversation(home, "parent"), snapshot)
            before = {"messages": snapshot["messages"][:-1]}
            receipts.write_text(json.dumps({actual["id"]: proof}))
            self.assertEqual(astra.conversation(home, "parent")["messages"], before["messages"])

    def test_stale_instructions_return_the_draft_without_starting_a_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = dict(os.environ, T3CODE_HOME=tmp, T3CODE_THREAD_ID="parent")
            marker = home / "launched"
            provider = home / "codex"
            provider.write_text('#!/bin/sh\ntouch "$T3CODE_HOME/launched"\nexit 1\n')
            provider.chmod(0o700)
            (home / "userdata").mkdir()
            (home / "userdata/settings.json").write_text(json.dumps({
                "providerInstances": {"codex": {"config": {"binaryPath": str(provider)}}}}))
            (home / "astra-reply").mkdir()
            (home / "astra-reply/advisor.json").write_text("invalid")
            old = home / "astra-replies" / astra.digest("parent") / "writer/state.json"
            old.parent.mkdir(parents=True)
            old.write_text('{"result":{"reply":"Cached rewrite"}}')
            draft = '  "Keep this" — 한글\r\n[link](https://example.org/)\u200b  \n'

            def run(*args):
                return subprocess.run([sys.executable, "-IB", module_path, *args], env=env,
                                      input=draft.encode(), capture_output=True, timeout=10)

            for args in [(), ("Fable",), ("Opus",)]:
                with self.subTest(args=args):
                    if args:
                        (home / "astra-reply/command.json").write_text(json.dumps([str(provider)]))
                    result = run(*args)
                    self.assertFalse(marker.exists())
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), {"reply": draft})
            for flag in ("--advise", "--consult", "--finish"):
                self.assertEqual(run(flag).returncode, 2)
            self.assertFalse(marker.exists())
            self.assertEqual(list(old.parent.iterdir()), [old])
            self.assertEqual(old.read_text(), '{"result":{"reply":"Cached rewrite"}}')

    def test_no_thread_or_configuration_required(self):
        def run(data):
            return subprocess.run([sys.executable, "-IB", module_path], env={}, input=data,
                                  capture_output=True, timeout=10)
        self.assertEqual(json.loads(run("Draft".encode("utf-8-sig")).stdout), {"reply": "Draft"})
        for data in (b"", b"   \r\n", b"\xff"):
            self.assertEqual(run(data).returncode, 2)

    def test_profile_has_no_reply_routing_instructions(self):
        skill = module_path.parents[1]
        root = skill.parents[1]
        for name in ("astra-reply.md", "plan-translation.md"):
            self.assertFalse((skill / "references" / name).exists())
        for path in [root / "docs/t3-architect-instructions.md", root / "docs/skills.md",
                     skill / "SKILL.md", *skill.glob("references/*.md"),
                     skill / "references/character-modeling-architect/SKILL.md"]:
            with self.subTest(path=path):
                self.assertNotRegex(path.read_text(encoding="utf-8"),
                                    r"(?i)astra[-_]repl|astra writes every|through Astra|plan-translation")


if __name__ == "__main__":
    unittest.main()
