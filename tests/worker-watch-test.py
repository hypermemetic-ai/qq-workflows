"""A seat hears once when the record says one of its workers has stopped."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = (Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect"
          / "scripts/worker_watch.py")
NOW = datetime.now(timezone.utc)


def ago(**span):
    return (NOW - timedelta(**span)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class WorkerWatch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        (self.home / "userdata").mkdir()
        self.db = sqlite3.connect(self.home / "userdata/statev2.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE orchestration_v2_projection_runs
                (run_id, thread_id, ordinal, status, requested_at, completed_at, payload_json);
            CREATE TABLE orchestration_v2_projection_threads
                (thread_id, title, updated_at, deleted_at, archived_at, payload_json);
            CREATE TABLE orchestration_v2_projection_subagents
                (subagent_id, thread_id, child_thread_id, status, started_at, completed_at);
            CREATE TABLE orchestration_v2_projection_provider_threads
                (thread_id, payload_json, provider_thread_id, provider_instance_id);
        """)
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('seat',?,'p','claude')",
                        (json.dumps({"nativeThreadRef": {"nativeId": "native-1", "strength": "strong"}}),))
        self.db.commit()
        (self.home / "userdata/environment-id").write_text("env-1")
        (self.home / "workflow-support").mkdir()
        (self.home / "workflow-support/registry.json").write_text(json.dumps(
            {"environmentId": "env-1", "seats": {"seat": []}}))

    def worker(self, name, task, runs, parent="seat", started=None, active=None):
        """runs: (status, requested, completed) in order; the last one is what the record ends on."""
        self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,?,?,NULL,NULL,'{}')",
                        (name, f"Worker  {name}", active or runs[-1][2] or runs[-1][1]))
        self.db.execute("INSERT INTO orchestration_v2_projection_subagents VALUES (?,?,?,?,?,NULL)",
                        (f"s-{name}", parent, name, task, started or runs[0][1]))
        for ordinal, (status, requested, completed) in enumerate(runs, 1):
            self.db.execute("INSERT INTO orchestration_v2_projection_runs VALUES (?,?,?,?,?,?,'{}')",
                            (f"r-{name}-{ordinal}", name, ordinal, status, requested, completed))
        self.db.commit()

    def run_cli(self, *args, stdin=None, thread="seat"):
        env = {**os.environ, "T3CODE_HOME": str(self.home)}
        env.pop("T3CODE_THREAD_ID", None)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=stdin, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        return proc.stdout

    def hook(self, event="UserPromptSubmit", thread="seat", session="none"):
        out = self.run_cli("hook", stdin=json.dumps({"hook_event_name": event, "session_id": session}),
                           thread=thread)
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def test_a_failed_run_handed_back_as_done_is_told_once(self):
        # The task reads completed, as it did when a failure was announced as a completion.
        self.worker("jab", "completed", [("completed", ago(hours=3), ago(hours=3)),
                                         ("failed", ago(hours=2, minutes=10), ago(hours=2))])
        self.worker("fine", "running", [("running", ago(minutes=20), None)], active=ago(minutes=1))
        self.worker("review", "completed", [("completed", ago(hours=5), ago(hours=4))])
        text = self.hook()
        self.assertTrue(text.startswith("Worker stopped on an error, was handed back as finished and has not run "
                                        "since: Worker jab, "), text)
        self.assertTrue(text.endswith(" UTC. Restart it or drop it."), text)
        self.assertEqual(text.count("\n"), 0)
        self.assertEqual(self.hook(), "")                      # unchanged: not on every prompt
        self.assertEqual(self.hook("SessionStart"), text)      # again after a compaction or restart
        self.assertEqual(self.hook(thread=None, session="native-1"), text)   # another session of the seat
        # Restarted: the notice goes, and a later stop is told again.
        self.db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('r-jab-3','jab',3,'running',?,NULL,'{}')",
                        (ago(minutes=1),))
        self.db.execute("UPDATE orchestration_v2_projection_threads SET updated_at=? WHERE thread_id='jab'",
                        (ago(minutes=1),))
        self.db.commit()
        self.assertEqual(self.hook(), "")
        self.db.execute("UPDATE orchestration_v2_projection_runs SET status='failed', completed_at=? "
                        "WHERE run_id='r-jab-3'", (ago(seconds=5),))
        self.db.commit()
        self.assertIn("Worker jab", self.hook())

    def test_enrolled_project_keeps_list_but_no_worker_notices(self):
        self.worker("jab", "completed", [("failed", ago(hours=1), ago(hours=1))])
        self.db.execute("ALTER TABLE orchestration_v2_projection_threads ADD COLUMN project_id")
        self.db.execute("INSERT INTO orchestration_v2_projection_threads(thread_id,project_id) VALUES ('seat','art')")
        self.db.commit()
        route = self.home / "workflow-support/instructions.json"
        route.write_text(json.dumps(dict(version=1, projects={"art":{}}, rules=[], documents={})))
        self.assertEqual(self.hook("SessionStart", thread=None, session="native-1"), "")
        self.assertEqual(self.hook(), "")
        self.assertFalse((route.parent / "worker-watch.sqlite").exists())
        self.assertIn("Worker jab", self.run_cli("list"))
        route.unlink()
        self.assertIn("Worker jab", self.hook())

    def test_other_stalls_and_what_is_left_alone(self):
        self.worker("queued", "idle", [("failed", ago(days=2), ago(days=2)), ("queued", ago(hours=5), None)])
        # A run left queued in the record for days, whatever was done about its task since.
        self.worker("stale", "idle", [("queued", ago(days=2), None)])
        self.worker("forgotten", "waiting", [("completed", ago(days=3), ago(days=2))])
        self.worker("quiet", "waiting", [("completed", ago(hours=5), ago(hours=4))])
        self.worker("silent", "running", [("running", ago(hours=6), None)], active=ago(hours=2))
        # Sent a message in the middle of its run: the message waits its turn, the worker is working.
        self.worker("busy", "running", [("running", ago(hours=1), None), ("queued", ago(minutes=30), None)])
        self.worker("waiting", "waiting", [("completed", ago(hours=1), ago(minutes=30))])
        self.worker("old", "failed", [("failed", ago(days=3), ago(days=3))], started=ago(hours=2))
        self.worker("cut", "interrupted", [("interrupted", ago(hours=2), ago(hours=1))])
        # Handed back as failed, or dropped by the seat: it was told, and may have replaced the worker.
        self.worker("told", "failed", [("failed", ago(hours=2), ago(hours=1))])
        self.worker("dropped", "cancelled", [("failed", ago(hours=2), ago(hours=1))])
        self.worker("elsewhere", "completed", [("failed", ago(hours=1), ago(hours=1))], parent="other-seat")
        text = self.hook("SessionStart")
        self.assertEqual(len(text.splitlines()), 3, text)
        self.assertIn("Worker's run was queued and never started: Worker queued, queued ", text)
        self.assertIn(" and has not handed back: Worker quiet. Check what it is waiting on.", text)
        self.assertIn("Worker's run is open but nothing has happened in it since ", text)
        self.assertIn(": Worker silent. Check it.", text)
        for name in ("busy", "waiting", "old", "cut", "told", "dropped", "stale", "forgotten", "elsewhere"):
            self.assertNotIn(f"Worker {name}", text)
        listed = self.run_cli("list")
        self.assertIn("Worker silent: last run running ", listed)
        self.assertIn("task running  <- run open, nothing happening", listed)
        self.assertIn("Worker cut: last run interrupted ", listed)
        self.assertRegex(listed, r"Worker busy: last run running [^;]*, last activity [^;]*; task running\n")
        self.assertNotIn("elsewhere", listed)
        self.assertIn("The record shows no worker", self.run_cli("list", thread="nobody"))

    def test_a_reused_worker_is_shown_with_the_task_it_is_on_now(self):
        self.worker("board", "completed", [("completed", ago(hours=5), ago(hours=4)), ("running", ago(minutes=6), None)],
                    started=ago(hours=5))
        self.worker("first", "running", [("running", ago(minutes=3), None)])
        self.db.execute("ALTER TABLE orchestration_v2_projection_subagents ADD COLUMN payload_json")
        self.db.execute("UPDATE orchestration_v2_projection_subagents SET payload_json=? WHERE subagent_id='s-board'",
                        (json.dumps({"title": "Worker  board", "prompt": "Make the board."}),))
        # A message to the finished worker: a new task on the same thread, under the thread's first name.
        self.db.execute("INSERT INTO orchestration_v2_projection_subagents VALUES (?,?,?,?,?,NULL,?)",
                        ("s-board-2", "seat", "board", "running", ago(minutes=6),
                         json.dumps({"title": "Worker  board", "prompt": "New task:\n  try the  second fit " + "x" * 200})))
        self.db.execute("UPDATE orchestration_v2_projection_subagents SET payload_json=? WHERE subagent_id='s-first'",
                        (json.dumps({"prompt": "Build it."}),))
        self.db.commit()
        listed = self.run_cli("list")
        self.assertIn('Worker board (the thread\'s first name; its latest task began: "New task: try the second fit xxx', listed)
        self.assertRegex(listed, r'x{3}\.\.\."\): last run running ')
        # A worker on its first task keeps its plain name.
        self.assertIn("Worker first: last run running ", listed)

    def test_only_seats_hear_and_nothing_is_said_when_all_is_well(self):
        self.worker("gone", "completed", [("failed", ago(hours=1), ago(hours=1))], parent="worker-thread")
        self.assertEqual(self.hook("SessionStart", thread="worker-thread"), "")
        self.worker("fine", "running", [("running", ago(minutes=5), None)])
        self.assertEqual(self.hook("SessionStart"), "")
        self.assertEqual(self.hook(), "")
        self.assertFalse((self.home / "workflow-support/worker-watch.sqlite").exists())
        self.assertEqual(self.run_cli("hook", stdin="not json"), "")


if __name__ == "__main__":
    unittest.main()
