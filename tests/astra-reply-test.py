"""Legacy reply compatibility and the shared owner history and clock readers."""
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
            self.assertEqual(astra.arrived_since(home, "parent", before)[0]["via"], actual["via"])
            receipts.write_text(json.dumps({actual["id"]: proof}))
            self.assertEqual(astra.conversation(home, "parent")["messages"], before["messages"])
            self.assertIsNone(astra.arrived_since(home, "parent", before))

    def test_times_the_clock_has_not_reached_are_named(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 10, 9, 31, 27, tzinfo=timezone.utc)
        found = astra.unreached_times(
            "Follow-up to the 09:2xZ update. I stopped the trial at 09:4xZ, and the build landed 09:45Z. "
            "Sent 09:30:14Z. On 7 Dec 16:54Z they said so; 8 Dec 09:4xZ and 2026-12-09T09:40Z are other days; "
            "10 Dec 09:50Z and 2026-12-10T09:33:00Z are today. Version 2 was 09:40Z. Due 12:00Z; quoted 16:54Z.", now)
        self.assertEqual(found, [("09:2xZ", "a digit left open"), ("09:4xZ", "a digit left open"),
                                 ("09:45Z", "later than now"), ("09:50Z", "later than now"),
                                 ("09:33:00Z", "later than now"), ("09:40Z", "later than now")])
        self.assertEqual(astra.clock_line(found[:1], now),
                         "It is 09:31Z, 10 Dec. In your draft: 09:2xZ (a digit left open).")
        self.assertEqual(astra.clock_line([], now), "It is 09:31Z, 10 Dec.")
        # The present minute rounded up is not ahead; a minute later is, and so is a second given exactly.
        self.assertEqual(astra.unreached_times("verified 09:20-09:32Z", now), [])
        self.assertEqual(astra.unreached_times("at 09:33Z and 09:31:40Z", now),
                         [("09:33Z", "later than now"), ("09:31:40Z", "later than now")])
        # A plan is not a stamp; a range that ends ahead is.
        self.assertEqual(astra.unreached_times("results by 09:50Z, next check at 09:45Z, planned for 09:40Z", now), [])
        self.assertEqual(astra.held_times("Checked by me 09:27–09:36Z; due 09:50Z; at 09:2xZ", now), ["09:36Z"])
        # Only a report of finished work is held; quotations, plans and other prose pass.
        self.assertEqual(astra.held_times("Both workers started at 09:38Z.", now), ["09:38Z"])
        self.assertEqual(astra.held_times("P1b result (verified by me 09:4x Z: rerun reproduces).", now), ["09:4x Z"])
        self.assertEqual(astra.held_times("Checked 09:40 UTC; due 09:50 UTC.", now), ["09:40 UTC"])
        self.assertEqual(astra.held_times("Owner at ~09:45Z: \"so?\"\n3. Six done. [duels summary at ~09:45Z]", now),
                         ["09:45Z"])
        self.assertEqual(astra.held_times("The next check at 09:45Z. Review lands about 09:45Z. Due at 09:50Z.", now), [])
        self.assertEqual(astra.held_times('The bad stamp read "verified 09:27–09:36Z". I\'ll look at 09:50Z. '
                                          "Review lands about 09:45Z. They’ll have tested “by 09:40Z”.", now), [])
        # A clock given as the present is held when even its earliest reading is ahead.
        self.assertEqual(astra.held_times("Update (Models). Clock 09:4xZ 10 Dec. Nothing changes.", now), ["09:4xZ"])
        self.assertEqual(astra.held_times("Clock 09:3xZ. Started 09:4xZ. Results due 09:4xZ.", now), ["09:4xZ"])
        self.assertEqual(astra.held_times("It is 09:3xZ; next check by 09:5xZ.", now), [])
        self.assertEqual(astra.held_times("It is due at 09:45Z; the clock line read 09:2xZ.", now), [])
        # A worker instruction is held for any time ahead that is not a plan or a quotation.
        order = "Models, 2026-12-10 09:40Z. New assignment. Report by 09:50Z; the checker will rerun at 09:45Z."
        self.assertEqual(astra.held_times(order, now), [])
        self.assertEqual(astra.held_times(order, now, finished_only=False), ["09:40Z"])
        self.assertEqual(astra.held_times('Steer (09:2xZ): keep "06:33Z" as quoted.', now, finished_only=False), [])
        # Another day's time, someone else's stamp and how long a job will run pass too.
        self.assertEqual(astra.held_times("He approved it 11-24 09:55Z. Your report said 09:38Z. B has the card "
                                          "(to ~09:50Z).", now, finished_only=False), [])
        self.assertEqual(astra.held_times("Ratio 3-40 09:55Z.", now, finished_only=False), ["09:55Z"])
        self.assertEqual(astra.held_times("On 12-04 at 09:39Z you said so; his 11-24 rule (09:45Z) holds; the first "
                                          "table at or after 09:50Z.", now, finished_only=False), [])
        # Just before midnight a time just after it is ahead; yesterday evening's is not.
        late = datetime(2026, 12, 10, 23, 50, tzinfo=timezone.utc)
        self.assertEqual(astra.unreached_times("at 00:05Z and 23:40Z", late), [("00:05Z", "later than now")])
        early = datetime(2026, 12, 11, 0, 10, tzinfo=timezone.utc)
        self.assertEqual(astra.unreached_times("at 23:55Z, ratio 3:40, 25:10Z, 09:75Z", early), [])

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
        for path in [root / "docs/t3-architect-instructions.md", root / "docs/t3-openspec.md",
                     skill / "SKILL.md", *skill.glob("references/*.md"),
                     skill / "references/character-modeling-architect/SKILL.md"]:
            with self.subTest(path=path):
                self.assertNotRegex(path.read_text(encoding="utf-8"),
                                    r"(?i)astra[-_]repl|astra writes every|through Astra|plan-translation")


if __name__ == "__main__":
    unittest.main()
