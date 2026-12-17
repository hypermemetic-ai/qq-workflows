"""Exercise both timer lanes against temporary outboxes and a simulated stock T3."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect/scripts"
spec = importlib.util.spec_from_file_location("advisor_reports", SCRIPTS / "advisor_reports.py")
reports = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reports)
support = reports.sibling("workflow_support")


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "receiving"
        self.peer = Path(temp.name) / "reporting"
        self.inbox = {"threadId": "inbox", "environmentId": "receiving"}
        for home in (self.home, self.peer):
            data = home / "userdata"
            data.mkdir(parents=True)
            (data / "environment-id").write_text(home.name)
            folder = home / "workflow-support"
            folder.mkdir()
            config = {"environmentId": home.name, "inbox": self.inbox}
            (folder / "registry.json").write_text(json.dumps(config))
        with closing(sqlite3.connect(self.home / "userdata/statev2.sqlite")) as db:
            db.execute("""CREATE TABLE orchestration_v2_projection_messages
                    (thread_id, message_id, role, created_at, payload_json)""")
            db.execute("CREATE TABLE orchestration_v2_projection_runs(thread_id, status)")
            db.execute("CREATE TABLE orchestration_v2_projection_runtime_requests(thread_id, status, resolved_at)")
        env = patch.dict(os.environ, ADVISOR_REPORTS_SSH_HOST="test-peer",
                         ADVISOR_REPORTS_SOURCE_ENVIRONMENT="reporting")
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        self.private = self.peer / "local evidence.txt"
        self.private.write_text("whole draft must stay private")
        self.topic = "Tool missed on input"
        self.finding = "Original run and artifact show the skipped check."

    def enqueue(self, home=None, thread="architect", run="run-1", topic=None):
        return reports.enqueue(home or self.home, thread, run, self.private,
                               topic or self.topic, self.finding)

    def send(self, argv, *, input, **kwargs):
        os.fstat(kwargs["pass_fds"][0])
        self.assertEqual(argv, ["t3", "thread", "send", "--base-dir", str(self.home),
                                "--json", "inbox", "-"])
        text = input.decode()
        self.calls.append(text)
        self.assertNotIn(self.private.read_text(), text)
        key = "test-msg-" + str(len(self.calls))
        with closing(sqlite3.connect(self.home / "userdata/statev2.sqlite")) as db, db:
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?,?,?,?,?)",
                       ("inbox", key, "user", "now", json.dumps(dict(
                           text=text, createdBy="agent", creationSource="mcp"))))
        return subprocess.CompletedProcess(argv, 0, json.dumps(
            dict(threadId="inbox", delivery="queued", messageId=key)).encode())

    def pending(self, home):
        with closing(reports.outbox(home)) as db:
            return db.execute("SELECT count(*) FROM reports WHERE delivered=0").fetchone()[0]

    def run_state(self, *states):
        with closing(sqlite3.connect(self.home / "userdata/statev2.sqlite")) as db, db:
            db.execute("DELETE FROM orchestration_v2_projection_runs")
            db.executemany("INSERT INTO orchestration_v2_projection_runs VALUES ('inbox',?)",
                           [(s,) for s in states])

    def test_busy_burst_both_hosts_and_direct_input(self):
        self.run_state("running")
        cfg = support.registry(self.home)
        keys = [self.enqueue(self.home if i % 2 else self.peer, topic=f"Case {i}") for i in range(12)]
        with patch.object(reports, "remote_exchange", side_effect=lambda _, req: reports.source_exchange(self.peer, req)), \
                patch.object(reports.subprocess, "run", side_effect=self.send):
            reports.drain(self.home, False)
            reports.drain(self.home, True)
            self.assertEqual((self.pending(self.home), self.pending(self.peer), self.calls), (0, 0, []))
            with support.database(self.home) as db:
                items = support.open_cases(self.home, cfg, db)
                self.assertEqual({x["id"] for x in items}, set(keys))
                self.assertEqual({x["environment"] for x in items}, {"reporting", "receiving"})
                self.assertTrue(all(self.finding in text for _,text in support.cases(self.home,cfg,db)))
                args = Namespace(case=keys[0],outcome="non-method",related_case=None,trial=None,hook=[],operator=[])
                support.close_case(self.home, cfg, db, args, "Already repaired.")
            self.run_state("running","queued")
            with patch.object(reports, "BUSY_SECONDS", 0):
                reports.drain(self.home,False)
                self.assertFalse(self.calls)
                self.run_state("running")
                reports.drain(self.home,False)
            self.run_state()
            reports.drain(self.home,True)
        notice, = self.calls
        self.assertTrue(notice.startswith(reports.DIGEST))
        self.assertNotIn(keys[0],notice)
        self.assertNotIn(self.finding,notice)
        self.assertTrue(all(k in notice for k in keys[1:]))
        with support.database(self.home) as db:
            self.assertEqual(len(support.cases(self.home,cfg,db)),12)
            self.assertEqual(len(support.open_cases(self.home,cfg,db)),11)

    def test_private_pi_receipt_replay_and_digest(self):
        cfg = support.registry(self.home)
        key, other = "issue-" + "a" * 64, "issue-" + "b" * 64
        # The supplying fork has already committed a private case. A lost
        # receipt for the timer's ordinary notification must not duplicate it.
        body = f"[workflow case] Pi fork {key}\nTopic: Test\nFinding: Example"
        self.enqueue()
        with patch.object(reports.subprocess, "run", side_effect=self.send):
            reports.drain(self.home, False)
        with closing(support.dispositions(self.home)) as journal, journal:
            journal.execute("INSERT INTO advisor_inbox(inbox,id,report) VALUES('inbox',?,?)", (key,body))
        def lost(*args, **kwargs):
            self.send(*args, **kwargs)
            raise subprocess.TimeoutExpired("t3", 90)
        with patch.object(reports.subprocess, "run", side_effect=lost), self.assertRaises(subprocess.TimeoutExpired):
            reports.notify(self.home, support, self.inbox)
        with patch.object(reports.subprocess, "run", side_effect=AssertionError("duplicate notice")):
            reports.notify(self.home, support, self.inbox)
        with closing(sqlite3.connect(self.home / "userdata/statev2.sqlite")) as db, db:
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('inbox','digest','user','now',?)",
                       (json.dumps(dict(text=reports.DIGEST + other, createdBy="agent", creationSource="mcp")),))
        with support.database(self.home) as db:
            self.assertIn(other, reports.prior_notices(db, "inbox"))
            self.assertEqual([k for k,text in support.cases(self.home,cfg,db) if text==body], [key])

    def test_lost_digest_receipt_with_new_arrival(self):
        keys = [self.enqueue(topic=f"B{i}") for i in range(3)]
        def lost(*a,**kw):
            self.send(*a,**kw)
            raise subprocess.TimeoutExpired("t3",90)
        with patch.object(reports.subprocess,"run",side_effect=lost), self.assertRaises(subprocess.TimeoutExpired):
            reports.drain(self.home,False)
        last = self.enqueue(topic="Later")
        with patch.object(reports.subprocess,"run",side_effect=self.send):
            reports.drain(self.home,False)
        first, second = self.calls
        self.assertTrue(all(k in first and k not in second for k in keys))
        self.assertIn(last,second)
        self.assertEqual(self.pending(self.home),0)

    def test_fresh_human_steer_and_unanswered_question_take_priority(self):
        self.enqueue()
        self.run_state("running")
        with patch.object(reports.subprocess, "run", side_effect=self.send):
            reports.drain(self.home,False)
            with closing(support.dispositions(self.home)) as db, db:
                db.execute("UPDATE advisor_inbox SET received='2025-01-01T00:00:00Z'")
            with closing(sqlite3.connect(self.home / "userdata/statev2.sqlite")) as db:
                db.execute("""INSERT INTO orchestration_v2_projection_messages
                    VALUES ('inbox','steer','user',strftime('%Y-%m-%dT%H:%M:%fZ','now'),?)""",
                    (json.dumps(dict(createdBy="user",creationSource="mobile",text="Wait")),))
                db.commit()
                reports.drain(self.home,False)
                self.assertFalse(self.calls)
                self.run_state()
                db.execute("INSERT INTO orchestration_v2_projection_runtime_requests VALUES ('inbox','pending',NULL)")
                db.commit()
                reports.drain(self.home,False)
                self.assertFalse(self.calls)
                db.execute("UPDATE orchestration_v2_projection_runtime_requests SET status='resolved'")
                db.commit()
                reports.drain(self.home,False)
                self.assertEqual(len(self.calls),1)

    def test_failed_notification_does_not_block_next_batch(self):
        for i in range(reports.BATCH+1):
            self.enqueue(topic=f"B{i}")
        with patch.object(reports.subprocess,"run",side_effect=OSError("down")):
            for n in [1,0]:
                with self.assertRaises(OSError):
                    reports.drain(self.home,False)
                self.assertEqual(self.pending(self.home),n)
        with support.database(self.home) as db:
            self.assertEqual(len(support.open_cases(self.home,support.registry(self.home),db)), reports.BATCH+1)
        with patch.object(reports.subprocess,"run",side_effect=self.send), \
                patch.object(reports,"remote_exchange",side_effect=OSError("peer asleep")):
            with self.assertRaises(OSError):
                reports.drain(self.home,True)
            reports.drain(self.home,False)
        self.assertEqual(len(self.calls),2)

    def test_no_ack_without_storage(self):
        self.enqueue()
        with patch.object(reports, "receive", side_effect=sqlite3.OperationalError("full")), \
                self.assertRaises(sqlite3.OperationalError):
            reports.drain(self.home,False)
        self.assertEqual(self.pending(self.home),1)
        with patch.object(reports.subprocess,"run",side_effect=self.send):
            reports.drain(self.home,False)
        self.assertEqual(self.pending(self.home),0)

    def test_enqueue_atomic_concurrent_dedupe_and_bounded_recall(self):
        with patch.object(reports.subprocess, "run", side_effect=AssertionError("network on enqueue")):
            with ThreadPoolExecutor(6) as pool:
                ids = list(pool.map(lambda n: self.enqueue(run=str(n)), range(30)))
            self.assertEqual({self.enqueue(topic="  TOOL   missed on input ")}, set(ids))
            self.assertEqual(self.pending(self.home), 1)
            self.enqueue(thread="other")
            for n in range(26):
                self.enqueue(topic=f"Incident {n}")
        self.assertEqual(reports.recent(self.home, "architect"),
                         [f"Incident {n}" for n in reversed(range(2, 26))])
        self.assertEqual(reports.recent(self.home, "other"), [self.topic])

    def test_same_topic_after_delivery_is_a_new_occurrence(self):
        first = self.enqueue(run="run-1")
        with patch.object(reports.subprocess, "run", side_effect=self.send):
            reports.drain(self.home, False)
            # The advisor names a later incident after the delivered one.
            second = self.enqueue(run="run-2", topic="  tool MISSED on input")
            self.assertNotEqual(second, first)
            self.assertEqual(self.enqueue(run="run-3"), second)  # collapses until delivered
            self.assertEqual(self.pending(self.home), 1)
            reports.drain(self.home, False)
        self.assertEqual((self.pending(self.home), len(self.calls)), (0, 2))
        self.assertNotIn("Occurrence:", self.calls[0])
        self.assertIn(f"Astra advisor {second}", self.calls[1])
        self.assertIn("Occurrence: 2\n", self.calls[1])
        self.assertIn("Run: run-2", self.calls[1])
        self.assertEqual(reports.recent(self.home, "architect"), ["tool MISSED on input"])

    def test_correction_survives_ack_of_inflight_report(self):
        first = self.enqueue()
        source = support.registry(self.home)
        request = dict(inbox=source["inbox"], source=source["environmentId"], ack=[])
        original, = reports.source_exchange(self.home, request)
        self.assertEqual(original["finding"], self.finding)
        self.finding = "Correction. The original result came from an earlier input."
        second = self.enqueue(run="run-2", topic=" tool MISSED on input ")
        self.assertNotEqual(first, second)
        self.assertEqual(second, self.enqueue(run="run-2"))
        reports.source_exchange(self.home, dict(request, ack=[first]))
        correction, = reports.source_exchange(self.home, request)
        self.assertEqual((second, 2, self.finding, "run-2"), (
            correction["id"], correction["occurrence"], correction["finding"], correction["run"]))

    def test_fable_report_preserves_case_id_and_attribution(self):
        key = reports.enqueue(self.home, "art", "run", self.private, self.topic, self.finding, advisor="Fable")
        with patch.object(reports.subprocess,"run",side_effect=self.send):
            reports.drain(self.home,False)
        self.assertIn(f"Fable advisor {key}",self.calls[0])
        self.assertIn("Reporter: Fable advisor for thread art",self.calls[0])
        with support.database(self.home) as db:
            self.assertEqual(support.cases(self.home,support.registry(self.home),db),[(key,self.calls[0])])

    def test_denied_state_reports_once_without_a_verdict_then_recovers(self):
        writer = reports.sibling("astra_reply")
        folder = self.home / "astra-replies" / writer.digest("lead")
        source = writer.save_draft(folder, self.private.read_text())
        state = folder / "state.json"
        pending = dict(topic=self.topic, finding=self.finding, run="previous", draft_path=str(source))
        original = json.dumps(dict(source_thread="lead", pending_findings=[pending]))
        state.write_text(original)
        reporter = writer.CaseReporter(self.home, "lead", advice_only=True)
        snap = dict(thread=dict(activeRunId="current"), messages=[])

        read = Path.read_text
        def deny_state(path, *args, **kwargs):
            if path == state:
                raise PermissionError(path)
            return read(path, *args, **kwargs)

        def denied():
            with patch.object(Path, "read_text", deny_state), patch.object(writer.time, "sleep"), \
                    patch.object(writer, "invoke") as invoke:
                with self.assertRaisesRegex(writer.AdvisorStateDenied, "No advice"):
                    writer.review(folder, snap, "lead", "private", None, reporter=reporter,
                                  saved_draft=source, finish=True)
                invoke.assert_not_called()
            self.assertEqual(state.read_text(), original)

        denied()
        # The timer can deliver the helper report while the old finding is still inaccessible.
        with patch.object(Path, "read_text", deny_state), patch.object(reports.subprocess, "run", side_effect=self.send):
            reports.drain(self.home, False)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("Advisor helper", self.calls[0])
        self.assertIn("remained unread", self.calls[0])
        self.assertNotIn("Check file ownership", self.calls[0])
        self.assertIn("Run: current", self.calls[0])
        with support.database(self.home) as db:
            (key, _), = support.cases(self.home, support.registry(self.home), db)
            self.assertTrue(key.startswith("advisor-"))
        denied()
        self.assertEqual(self.pending(self.home), 0)
        with patch.object(writer, "invoke", return_value=("s", '{"reconsider":"Continue the work."}', {})):
            result = writer.review(folder, snap, "lead", "private", None, reporter=reporter, saved_draft=source)
        self.assertIn("reconsider", result)
        self.assertEqual(self.pending(self.home), 1)
        self.assertIn(self.topic, reporter.recent())
        self.assertFalse(state.with_suffix(".denied").exists())

    def test_goal_observations_collapse_and_are_private_and_bounded(self):
        def observe(status, **kw):
            return reports.observe_goal(self.home,"art",dict(status=status,**kw))
        self.assertFalse(observe("active",objective="Fit the whole"))
        self.assertFalse(observe("active",objective="Fit the whole"))
        self.assertEqual(observe("complete")[0]["goal"]["objective"],"Fit the whole")
        self.assertEqual(len(observe("unknown")),2)
        past=observe("active",objective="Show a sleeve")
        self.assertEqual([v["goal"]["status"] for v in past],["active","complete"])
        for i in range(7):
            past=observe("active",objective=str(i))
        self.assertEqual([v["goal"]["objective"] for v in past],["2","3","4","5"])
        self.assertFalse(reports.observe_goal(self.home,"other",dict(status="active")))
        self.assertEqual(self.pending(self.home),0)

    def test_no_receipt_after_projection_retries_once_and_closes_stable_id(self):
        case = self.enqueue(self.peer, run=None)
        def transport(host, request):
            self.assertEqual(host, "test-peer")
            return reports.source_exchange(self.peer, request)
        def lost_cli_receipt(*args, **kwargs):
            self.send(*args, **kwargs)
            raise subprocess.TimeoutExpired("t3", 90)
        with patch.object(reports, "remote_exchange", side_effect=transport):
            with patch.object(reports.subprocess, "run", side_effect=lost_cli_receipt):
                with self.assertRaises(subprocess.TimeoutExpired):
                    reports.drain(self.home, True)
            self.assertEqual(self.pending(self.peer), 0)  # durable receipt precedes the wake
            with patch.object(reports.subprocess, "run", side_effect=AssertionError("second wake")):
                reports.drain(self.home, True)
            self.assertEqual(self.pending(self.peer), 0)
        self.assertIn("thread architect in environment reporting", self.calls[0])
        self.assertIn("Run: unavailable", self.calls[0])
        self.assertIn(str(self.private), self.calls[0])
        config = support.registry(self.home)
        with support.database(self.home) as db:
            self.assertEqual(support.cases(self.home, config, db), [(case, self.calls[0])])
            args = Namespace(case=case, outcome="non-method", related_case=None, trial=None, hook=[], operator=[])
            support.close_case(self.home, config, db, args, "Checked source.")
            self.assertIn("Checked source.", support.inbox_rows(self.home, config, db)[0][2])

    def test_outage_and_overlapping_drains(self):
        self.enqueue()
        self.enqueue(thread="inbox")
        with patch.object(reports.subprocess, "run", side_effect=OSError("T3 offline")):
            with self.assertRaises(OSError):
                reports.drain(self.home, False)
        self.assertEqual(self.pending(self.home), 0)  # replay the notice from the receiving journal
        started, release = threading.Event(), threading.Event()
        def busy(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(5))
            return self.send(*args, **kwargs)
        with patch.object(reports.subprocess, "run", side_effect=busy):
            with ThreadPoolExecutor(2) as pool:
                working = pool.submit(reports.drain, self.home, False)
                self.assertTrue(started.wait(5))
                try:
                    reports.drain(self.home, False)
                    self.enqueue(topic="Different incident")  # enqueue while T3 is busy
                finally:
                    release.set()
                working.result()
        self.assertEqual(self.pending(self.home), 1)
        self.assertEqual(len(self.calls), 1)

    def test_sleeping_peer_lost_ack_and_route_check(self):
        self.enqueue(self.peer)
        self.enqueue()
        def exchange(host, request):
            if request["ack"]:
                raise OSError("peer asleep before ack")
            return reports.source_exchange(self.peer, request)
        with patch.object(reports, "remote_exchange", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                reports.drain(self.home, True)
        with patch.object(reports.subprocess, "run", side_effect=self.send):
            reports.drain(self.home, False)
            with patch.object(reports, "remote_exchange", side_effect=exchange):
                with self.assertRaises(OSError):
                    reports.drain(self.home, True)
            with patch.object(reports, "remote_exchange",
                              side_effect=lambda _, req: reports.source_exchange(self.peer, req)):
                reports.drain(self.home, True)
        self.assertEqual((self.pending(self.home), self.pending(self.peer), len(self.calls)), (0, 0, 2))
        with self.assertRaises(ValueError):
            reports.source_exchange(self.peer, {"source": "reporting", "inbox": {}, "ack": []})

    def test_ssh_command_is_fixed_and_packet_is_stdin(self):
        with patch.object(reports.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, b'[]')) as run:
            request = {"inbox": self.inbox, "source": "reporting", "ack": []}
            self.assertEqual(reports.remote_exchange("test-peer", request), [])
        args, kwargs = run.call_args
        self.assertEqual(args[0][-2:], ["test-peer", reports.WINDOWS_EXCHANGE])
        self.assertEqual(json.loads(kwargs["input"]), request)
        self.assertFalse(kwargs.get("shell"))

    def test_isolated_export_process_recovers_committed_writer_state(self):
        writer = reports.sibling("astra_reply")
        thread = "original-seat"
        folder = self.peer / "astra-replies" / writer.digest(thread)
        folder.mkdir(parents=True)
        state = {"source_thread": thread, "pending_findings": [{
            "run": "original-run", "draft_path": str(self.private),
            "topic": "Déjà vu", "finding": self.finding}]}
        writer.write_state(folder / "state.json", state)
        request = {"inbox": self.inbox, "source": "reporting", "ack": []}
        def exchange():
            proc = subprocess.run([sys.executable, "-IB", reports.__file__, "exchange"],
                                  input=json.dumps(request).encode("ascii"),
                                  env={**os.environ, "T3CODE_HOME": str(self.peer)},
                                  capture_output=True, check=True)
            return json.loads(proc.stdout.decode("ascii"))
        packet, = exchange()
        self.assertEqual((packet["thread"], packet["run"], packet["topic"]),
                         (thread, "original-run", "Déjà vu"))
        self.assertNotIn(self.private.read_text(), json.dumps(packet))
        request["ack"] = [packet["id"]]
        self.assertEqual(exchange(), [])
        request["ack"] = []
        self.assertEqual(exchange(), [])


if __name__ == "__main__":
    unittest.main()
