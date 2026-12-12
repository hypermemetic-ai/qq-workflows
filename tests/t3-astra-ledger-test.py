"""Exercise the installed planner ledger CLI in a disposable T3 home."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import importlib.util
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "profiles/t3-astra/ledger.py"
THREAD = "mcp:fixture/親"
PINS = dict(workerRevision="profile-v1", workerDigest=sha256(SCRIPT.with_name("WORKER.md").read_bytes()).hexdigest())


def message(position, role="user", source="mobile", text="yes", **fields):
    return {"itemId": f"item-{position}", "messageId": f"message-{position}", "position": position, "visibility": "local",
            "type": f"{role}_message", "createdBy": role, "creationSource": source,
            "senderThreadId": None, "sourceThreadId": THREAD, "text": text,
            "textTruncated": False, **fields}


def row(subject, verdict, actor, action, **fields):
    return {"subject": subject, "authority": "owner item-12, approved preview",
            "evidence": f"preview r3, {subject}", "verdict": verdict,
            "question": None, "nextActor": actor, "nextAction": action, "handles": {}, **fields}


class LocalT3:
    """The service keeps receipts by original MCP caller, operation and request ID."""

    def __init__(self, home):
        directory = Path(home) / "userdata"
        directory.mkdir(parents=True)
        self.database = directory / "statev2.sqlite"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript("""
                CREATE TABLE orchestration_v2_projection_turn_items
                    (turn_item_id TEXT PRIMARY KEY, thread_id TEXT, type TEXT, payload_json TEXT);
                CREATE TABLE orchestration_v2_projection_messages
                    (message_id TEXT PRIMARY KEY, thread_id TEXT, run_id TEXT, payload_json TEXT);
                CREATE TABLE orchestration_v2_projection_subagents
                    (subagent_id TEXT PRIMARY KEY, thread_id TEXT, child_thread_id TEXT, origin TEXT, payload_json TEXT);
                CREATE TABLE orchestration_v2_projection_runs
                    (run_id TEXT PRIMARY KEY, thread_id TEXT, payload_json TEXT);
            """)
        self.workers = []
        self.messages = []

    def original(self, item, **extra):
        raw = dict(id=item["messageId"], threadId=item["sourceThreadId"], role="user",
                   createdBy=item["createdBy"], creationSource=item["creationSource"], text=item["text"], **extra)
        turn_item = dict(messageId=item["messageId"], **extra)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?, ?, ?, ?)",
                       (raw["id"], raw["threadId"], None, json.dumps(raw)))
            db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES (?, ?, ?, ?)",
                       (item["itemId"], raw["threadId"], "user_message", json.dumps(turn_item)))

    def send(self, caller, tool, payload):
        # T3 wraps stableCommandId in encodeURIComponent for task/child IDs.
        safe = "~()*!.'-"
        key = f"mcp:{quote(caller, safe=safe)}:{tool}:{quote(payload['clientRequestId'], safe=safe)}"
        with closing(sqlite3.connect(self.database)) as db, db:
            if tool == "delegate-task":
                suffix = "delegated-task:" + quote("command:" + key, safe=safe)
                result = dict(taskId="node:" + suffix, childThreadId="thread:" + suffix,
                              next="end turn for the completion wake")
                count = db.execute("INSERT OR IGNORE INTO orchestration_v2_projection_subagents VALUES (?, ?, ?, ?, ?)",
                                   (result["taskId"], THREAD, result["childThreadId"], "app_owned",
                                    json.dumps({"completionWake": "always"}))).rowcount
                if count:
                    self.workers.append(payload)
            else:
                result = dict(threadId=payload["threadId"], messageId="message:" + key,
                              runId="run-next", taskId="follow-up")
                db.execute("INSERT OR IGNORE INTO orchestration_v2_projection_runs VALUES (?, ?, ?)",
                           (result["runId"], result["threadId"], json.dumps({"delegatedTaskId": result["taskId"]})))
                count = db.execute("INSERT OR IGNORE INTO orchestration_v2_projection_messages VALUES (?, ?, ?, ?)",
                                   (result["messageId"], result["threadId"], "run-next",
                                    json.dumps({"senderThreadId": THREAD}))).rowcount
                if count:
                    self.messages.append(payload)
        return result


class LedgerTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.env = {**os.environ, "T3CODE_HOME": home.name, "T3CODE_THREAD_ID": THREAD}
        self.path = self.home / "astra-planner" / "threads" / sha256(THREAD.encode()).hexdigest() / "outcomes.json"
        self.t3 = LocalT3(home.name)

    def call(self, operation, *, error=None, **data):
        reply = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), operation], env=self.env,
                               input=json.dumps(data), text=True, encoding="utf-8", capture_output=True, timeout=15)
        if error:
            self.assertNotEqual(reply.returncode, 0)
            self.assertIn(error, reply.stderr)
            return
        self.assertEqual(reply.returncode, 0, reply.stderr)
        return json.loads(reply.stdout)

    def display(self, position=5, brief="Compare cuff against reference."):
        item = message(position, role="assistant", source="provider", text="Endorsed brief\n" + brief)
        return self.call("display", row="cuff", item=item, text=brief)

    def approve(self, version):
        item = message(10)
        self.t3.original(item)
        self.call("approve", row="cuff", version=version, scope="cuff preview", item=item)

    def dispatch(self, version, **kw):
        return self.call("dispatch", row="cuff", version=version, base="abc",
                         payload={"role": "implementation"}, **PINS, **kw)

    def intent(self, **kw):
        version = self.display()
        self.approve(version)
        return self.dispatch(version, **kw)

    def test_internal_assignment_uses_original_authority_without_display(self):
        item = message(10, text="Fix the cuff clipping on the kick.")
        self.t3.original(item)
        data = dict(row="cuff", text="Check cuff clearance against the kick.", scope=item["text"], item=item)
        version = self.call("assign", **data)
        self.assertEqual(self.call("assign", **data), version)
        self.call("assign", **{**data, "item": {**item, "text": "Replace the model."}}, error="differs")
        self.assertIn(data["text"], self.dispatch(version)["payload"]["task"])

    def test_approval_only_from_ordinary_owner_chat(self):
        # Each case has its own T3 home, the same display, and the exact same answer.
        commissioned = 0
        for source, author, sender, allowed in (
                ("web", "user", None, True), ("mobile", "user", None, True),
                ("mcp", "agent", "sibling", False), ("server", "user", None, False),
                ("mcp", "user", None, False)):
            with self.subTest(source=source, author=author):
                self.env["T3CODE_HOME"] = str(self.home / (source + author))
                t3 = LocalT3(self.env["T3CODE_HOME"])
                version = self.display()
                item = message(10, source=source, createdBy=author, senderThreadId=sender)
                t3.original(item)
                if allowed:
                    self.call("approve", row="cuff", version=version, scope="cuff preview", item=item)
                    send = self.dispatch(version)
                    t3.send("original", send["operation"], send["payload"])
                    commissioned += len(t3.workers)
                else:
                    self.call("approve", row="cuff", version=version, scope="cuff", item=item,
                              error="ledger:")
                    self.dispatch(version, error="approval")
                    self.assertFalse(self.call("show")["sends"])
        self.assertEqual(commissioned, 2)

    def test_scheduled_web_message_is_hidden_by_the_structured_view(self):
        version = self.display()
        item = message(10, source="web", text="yes")
        self.t3.original(item, scheduledTaskId="scheduled-task:nightly")
        # timelineItem projects web/user and bare "yes", omitting scheduledTaskId.
        for projected in (item, {**item, "scheduledTaskId": "scheduled-task:nightly"}):
            self.call("approve", row="cuff", version=version, scope="preview", item=projected,
                      error="scheduled tasks cannot approve")
        self.dispatch(version, error="approval")
        self.assertEqual(self.call("show")["sends"], {})
        self.call("approve", row="cuff", version=version, scope="preview",
                  item=message(11, source="web"), error="original local approval message unavailable")

    def test_stale_version_and_earlier_answer(self):
        v1 = self.display()
        self.approve(v1)
        v2 = self.display(12, brief="Produce the entire suit.")
        self.dispatch(v1, error="stale")
        self.call("approve", row="cuff", version=v1, scope="cuff", item=message(13), error="stale")
        self.call("approve", row="cuff", version=v2, scope="suit", item=message(10), error="this display")
        self.call("approve", row="cuff", version=v2, scope="suit", item=message(13, visibility="inherited"),
                  error="original local")
        self.dispatch(v2, error="approval")
        self.assertFalse(self.call("show")["sends"])

    def test_first_dispatch_and_recovery_without_namespace(self):
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                self.env["T3CODE_HOME"] = str(self.home / str(accepted))
                self.t3 = LocalT3(self.env["T3CODE_HOME"])
                send = self.intent()
                key = send["payload"]["clientRequestId"]
                stored = self.call("show")["sends"][key]
                self.assertEqual(stored, send)
                self.assertIsNone(stored["caller"])
                self.assertEqual(stored["brief"]["approval"]["itemId"], "item-10")
                self.assertEqual(stored["base"], "abc")
                self.assertIn("Compare cuff against reference.", send["payload"]["task"])
                self.assertIn(str(SCRIPT.with_name("WORKER.md")), send["payload"]["task"])
                self.assertIn(PINS["workerDigest"], send["payload"]["task"])
                self.assertIn(PINS["workerRevision"], send["payload"]["task"])
                self.assertIn("token_budget 3000000", send["payload"]["task"])
                self.assertEqual(send["payload"]["isolation"], "worktree")
                self.call("handover", error="unresolved")
                if accepted:
                    receipt = self.t3.send("session:/原", "delegate-task", send["payload"])
                    recovered = self.call("reconcile", request=key, caller="reopened")
                    self.assertEqual(recovered["receipt"]["taskId"], receipt["taskId"])
                    self.assertEqual(recovered["receipt"]["completionWake"], "always")
                    self.assertNotIn("payload", recovered)
                else:
                    retry = self.call("reconcile", request=key)
                    self.assertEqual(retry["payload"], send["payload"])
                    receipt = self.t3.send("session:/原", "delegate-task", retry["payload"])
                self.call("acknowledge", request=key, receipt=receipt)
                state = self.call("show")
                self.assertEqual(state["sends"][key]["caller"], "session:/原")
                self.assertEqual(state["rows"]["cuff"]["handles"]["childThreadId"], receipt["childThreadId"])
                self.assertEqual(state["rows"]["cuff"]["handles"]["next"], receipt["next"])
                self.assertEqual(state["rows"]["cuff"]["nextActor"], "worker")
                self.call("handover")
                self.assertEqual(len(self.t3.workers), 1)

    def test_known_namespace_change_either_side_of_acceptance(self):
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                self.env["T3CODE_HOME"] = str(self.home / str(accepted))
                self.t3 = LocalT3(self.env["T3CODE_HOME"])
                send = self.intent(caller="original")
                key = send["payload"]["clientRequestId"]
                self.assertEqual(self.call("reconcile", request=key, caller="original")["payload"], send["payload"])
                if accepted:
                    receipt = self.t3.send("original", "delegate-task", send["payload"])
                    found = self.call("reconcile", request=key, caller="reopened")
                    self.assertEqual(found["receipt"]["taskId"], receipt["taskId"])
                else:
                    self.call("reconcile", request=key, caller="reopened", error="caller changed")
                    self.call("handover", error="unresolved")
                    fresh = self.call("reconcile", request=key, caller="reopened", drainProof="old caller drained")
                    new_key = fresh["payload"]["clientRequestId"]
                    self.assertNotEqual(key, new_key)
                    self.assertEqual(fresh["payload"], {**send["payload"], "clientRequestId": new_key})
                    self.call("reconcile", request=key, error="resolved")
                    receipt = self.t3.send("reopened", "delegate-task", fresh["payload"])
                    self.call("acknowledge", request=new_key, receipt=receipt)
                self.assertEqual(len(self.t3.workers), 1)
                self.call("handover")

    def test_dispatch_is_immutable_and_local(self):
        version = self.display()
        self.approve(version)
        args = dict(row="cuff", version=version, base="abc", caller="original", **PINS)
        self.call("dispatch", **args, payload={"task": "unseen version"}, error="endorsed brief")
        self.call("dispatch", **args, payload={"role": "implementation",
                                              "target": {"environmentId": "remote"}}, error="local dispatch")
        original = self.dispatch(version)
        self.assertEqual(original, self.dispatch(version))
        self.call("dispatch", **args, payload={"role": "implementation", "title": "changed"},
                  error="different arguments")
        self.assertEqual(len(self.call("show")["sends"]), 1)

    def test_reconciliation_requires_one_exact_match_across_namespaces(self):
        version = self.display()
        self.approve(version)
        key = "cuff:%2F/親"
        send = self.call("dispatch", row="cuff", version=version, base="abc", **PINS,
                         payload={"role": "implementation", "clientRequestId": key})
        self.t3.send("a", "delegate-task", {**send["payload"], "clientRequestId": key + "-other"})
        self.assertEqual(self.call("reconcile", request=key)["payload"], send["payload"])
        self.t3.send("b", "delegate-task", send["payload"])
        self.t3.send("c", "delegate-task", send["payload"])
        self.call("reconcile", request=key, error="multiple T3 receipts")
        self.call("handover", error="unresolved")

    def test_research_commission_uses_worker_pin_and_astra_high(self):
        version = self.display()
        self.approve(version)
        args = dict(row="cuff", version=version, base="reference-r3", caller="original", payload={"role": "research"})
        self.call("dispatch", **args, workerRevision="r0", workerDigest="outdated", error="pins")
        send = self.call("dispatch", **args, **PINS)
        payload = send["payload"]
        self.assertEqual(payload["target"], {"providerInstanceId": "codex", "model": "gpt-6.3-astra", "options": {"reasoningEffort": "high"}})
        self.assertNotIn("token_budget", payload["task"])
        self.assertIn(PINS["workerDigest"], payload["task"])

    def test_reject_stale_worker_routes(self):
        version = self.display()
        self.approve(version)
        for target in ({"model": "claude-opus-5-5"}, {"model": "gpt-6.2-sol"},
                       {"providerInstanceId": "claudeAgent"}, {"driverKind": "claudeAgent"}):
            self.call("dispatch", row="cuff", version=version, base="abc", **PINS,
                      payload={"role": "implementation", "target": target}, error="on codex")
        self.assertEqual(len(self.call("show")["sends"]), 0)

    def test_recover_old_receipts_without_resending_to_the_old_model(self):
        payload = self.intent()["payload"]
        key = payload["clientRequestId"]
        state = json.loads(self.path.read_bytes())
        old = state["sends"][key]["payload"]
        old["target"] = {"model": "gpt-6.2-sol"}
        self.path.write_text(json.dumps(state))
        self.call("reconcile", request=key, error="on codex")
        self.t3.send("prior", "delegate-task", old)
        self.assertIn("receipt", self.call("reconcile", request=key))

    def bound_thread(self):
        workflow = self.home / "modeling-workflow.md"
        workflow.write_text("Pattern edits start in the garment tool.")
        proof = self.home / "reopen-proof.json"
        proof.write_text("{}")
        self.call("bind_workflow", paths=["relative.md"], authority="owner item-3", error="absolute")
        self.call("bind_workflow", paths=[str(workflow)], authority="owner item-3")
        return workflow, proof

    def test_bound_workflow_holds_an_approved_brief_that_omits_its_method(self):
        workflow, proof = self.bound_thread()
        version = self.display()
        self.approve(version)
        self.dispatch(version, error="bound workflow")
        self.dispatch(version, method={"operation": "refit the pattern"}, error="cite evidence")
        self.dispatch(version, method={"operation": "refit", "evidence": [str(self.home / "missing")]}, error="missing")
        self.assertEqual(self.call("show")["sends"], {})
        task = self.dispatch(version, method={"operation": "refit the pattern", "evidence": [str(proof)]})["payload"]["task"]
        self.assertIn(f"Applicable workflow: read {workflow} (SHA-256 {sha256(workflow.read_bytes()).hexdigest()})", task)
        self.assertIn(f"Method evidence: {proof}", task)
        self.assertIn("Operation the brief relies on: refit the pattern", task)
        self.assertIn("reopened artifact", task)

    def test_bound_dispatch_recovers_unchanged_after_the_workflow_moves_on(self):
        workflow, proof = self.bound_thread()
        version = self.display()
        self.approve(version)
        method = {"operation": "refit the pattern", "evidence": [str(proof)]}
        first = self.dispatch(version, method=method)
        workflow.write_text("A later revision of the workflow.")
        self.assertEqual(self.dispatch(version, method=method), first)
        self.dispatch(version, method={**method, "operation": "other"}, error="different arguments")
        self.assertEqual(len(self.call("show")["sends"]), 1)

    def test_bound_feasibility_test_needs_no_prior_evidence_and_stops_at_its_finding(self):
        self.bound_thread()
        version = self.display()
        self.approve(version)
        task = self.dispatch(version, method={"operation": "stitch the earlier pieces", "feasibility": True})["payload"]["task"]
        self.assertIn("limited feasibility test", task)

    def test_unbound_threads_and_research_keep_ordinary_dispatch(self):
        version = self.display()
        self.approve(version)
        task = self.dispatch(version)["payload"]["task"]
        self.assertNotIn("Applicable workflow", task)
        self.assertNotIn("Operation the brief relies on", task)

    def test_bound_research_carries_the_workflow_without_method_evidence(self):
        self.bound_thread()
        version = self.display(brief="Survey the earlier cloth runs.")
        self.approve(version)
        args = dict(row="cuff", version=version, base="r3", payload={"role": "research"}, **PINS)
        task = self.call("dispatch", **args)["payload"]["task"]
        self.assertIn("Applicable workflow", task)
        self.assertNotIn("Operation the brief relies on", task)

    def test_bound_production_return_is_held_until_its_report_is_checkable(self):
        _, proof = self.bound_thread()
        version = self.display()
        self.approve(version)
        send = self.dispatch(version, method={"operation": "refit the pattern", "evidence": [str(proof)]})
        receipt = self.t3.send("session", "delegate-task", send["payload"])
        self.call("acknowledge", request=send["payload"]["clientRequestId"], receipt=receipt)
        result = dict(rows={"cuff": row("cuff", "accepted", "planner", "show owner")}, taskId=receipt["taskId"])
        self.call("record", **result, resultId="r1", error="held: true")
        self.call("record", **result, resultId="r1", report={"operation": "refit", "tools": ["garment tool"]},
                  error="held: true")
        held = self.call("record", **result, resultId="r1", held=True)["cuff"]
        self.assertTrue(held["verdict"].startswith("held at review"))
        self.assertEqual(held["nextActor"], "planner")
        artifact = self.home / "reopened.blend"
        self.call("record", **result, resultId="r2", error="must exist",
                  report={"operation": "refit", "tools": ["garment tool"], "artifact": str(artifact)})
        artifact.write_bytes(b"blend")
        checked = self.call("record", **result, resultId="r2",
                            report={"operation": "refit", "tools": ["garment tool", "ZOZO"], "artifact": str(artifact)})
        self.assertEqual(checked["cuff"]["verdict"], "accepted")
        self.assertIn(sha256(b"blend").hexdigest(), checked["cuff"]["returnReport"]["artifact"])
        self.assertEqual(self.call("show")["rows"]["cuff"]["verdict"], "accepted")

    def test_unbound_return_records_without_a_report(self):
        send = self.intent()
        receipt = self.t3.send("session", "delegate-task", send["payload"])
        self.call("acknowledge", request=send["payload"]["clientRequestId"], receipt=receipt)
        recorded = self.call("record", rows={"cuff": row("cuff", "accepted", "planner", "merge")},
                             taskId=receipt["taskId"], resultId="r1")
        self.assertEqual(recorded["cuff"]["verdict"], "accepted")

    def test_withdrawn_unaccepted_send_does_not_force_a_dispatch_at_handover(self):
        send = self.intent()
        key = send["payload"]["clientRequestId"]
        args = dict(request=key, authority="item-11: stop cuff preview")
        self.call("withdraw_absent", **args, proof="", error="nonacceptance proof")
        self.call("handover", error="unresolved")
        self.call("withdraw_absent", **args, proof="original caller drained; original receipt absent")
        self.call("reconcile", request=key, caller="original", error="resolved")
        self.call("handover")
        self.assertEqual(self.call("status")[0]["verdict"], "withdrawn")

    def test_decisions_reach_initial_work_corrections_and_recovery(self):
        support = ROOT / "skills/t3-openspec-architect/scripts/workflow_support.py"
        scripts = self.home / "claude-architect/.claude/skills/t3-openspec-architect/scripts"
        scripts.mkdir(parents=True)
        (scripts / support.name).write_bytes(support.read_bytes())
        folder = self.home / "workflow-support"
        folder.mkdir()
        source = self.home / "review.md"
        source.write_text("Begin review\nBoth views\nEnd review")
        (self.home / "userdata/environment-id").write_text("fixture")
        (folder / "registry.json").write_text(json.dumps({
            "environmentId": "fixture", "inbox": {"environmentId": "fixture", "threadId": "qq"},
            "seats": {THREAD: [{"scope": "Review", "path": str(source), "start": "Begin review", "end": "End review"}]}}))
        with closing(sqlite3.connect(self.t3.database)) as db, db:
            db.execute("CREATE TABLE orchestration_v2_projection_threads(thread_id, deleted_at, payload_json)")
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('worker',NULL,?)",
                       (json.dumps({"lineage": {"parentThreadId": THREAD, "relationshipToParent": "subagent"}}),))
        original = self.intent()
        self.assertIn("Both views", original["payload"]["task"])
        source.write_text("Begin review\nAll three views\nEnd review")
        rows = {name: row("Film", "revise", "worker", "recheck", send={"payload": {
            "threadId": name, "message": "Reopen the result."}}) for name in ("worker", "unrelated")}
        self.call("record", itemId="correction", rows=rows)
        state = self.call("show")
        self.assertIn("All three views", state["currentWorkflowDecisions"])
        for name in rows:
            packet = state["sends"][state["rows"][name]["sendId"]]["payload"]["message"]
            self.assertEqual("All three views" in packet, name == "worker")
        self.assertEqual(original, state["sends"][original["payload"]["clientRequestId"]])

    def test_mixed_feedback_recovery_and_status(self):
        waiting = row("Collar", "question posted", "owner", "choose seam",
                      question="Keep the original seam?", handles={"item": "item-9"})
        wake = row("Boots", "research underway", "child", "return sources",
                   handles={"taskId": "t2", "next": "end turn; completion will wake parent"})
        self.call("record", itemId="item-9", rows={"collar": waiting, "boots": wake})
        updates = {"sleeve": row("Sleeve", "accepted", "planner", "integrate r3"),
                   "cuff": row("Cuff", "revise", "planner", "steer worker", send={
                       "caller": "original", "payload": {"threadId": "child-1", "message": "Shorten the cuff."}})}
        self.call("record", itemId="item-12", rows=updates)
        saved = self.call("show")
        self.assertEqual(saved["rows"]["collar"], waiting)
        self.assertEqual(saved["rows"]["boots"], wake)
        self.assertIn(saved["rows"]["cuff"]["sendId"], saved["sends"])
        self.assertEqual([(r["subject"], r["nextActor"]) for r in self.call("status")],
                         [("Collar", "owner"), ("Boots", "child"), ("Sleeve", "planner"), ("Cuff", "planner")])

    def test_restart_duplicate_and_new_terminal_result_on_same_task(self):
        result = {"taskId": "task-1", "resultId": "transfer-1"}
        rows = {"cuff": row("Cuff", "revise", "planner", "shorten cuff", send={
            "payload": {"message": "Shorten.", "threadId": "child-1"}})}
        disposition = self.call("record", **result, rows=rows)
        key = disposition["cuff"]["sendId"]
        # Each CLI call is a fresh process. No steer was sent before this restart.
        self.assertEqual(self.call("record", **result, rows={}), disposition)
        self.assertEqual(self.call("show")["revision"], 1)
        self.call("acknowledge", request=key, receipt={"commandId": "transfer-1"}, error="wrong target thread")
        payload = self.call("reconcile", request=key)["payload"]
        receipt = self.t3.send("original", "thread-send", payload)
        self.call("acknowledge", request=key, receipt={**receipt, "messageId": "other"},
                  error="clientRequestId")
        self.assertIsNone(self.call("show")["sends"][key]["receipt"])
        self.call("record", taskId="task-1", resultId="run-terminal-2",
                  rows={"cuff": row("Cuff", "accepted", "planner", "present preview")})
        self.assertEqual(self.call("reconcile", request=key, caller="reopened")["receipt"], receipt)
        self.call("acknowledge", request=key, receipt=receipt)
        self.assertEqual(self.call("record", **result, rows=rows), disposition)
        state = self.call("show")
        self.assertEqual(state["rows"]["cuff"]["verdict"], "accepted")
        self.assertEqual(state["rows"]["cuff"]["nextActor"], "planner")
        self.assertEqual(len(state["events"]), 2)
        self.assertEqual(len(state["sends"]), 1)
        self.assertEqual(state["sends"][key]["caller"], "original")
        self.assertEqual(len(self.t3.messages), 1)
        self.call("handover")

    def test_failed_batch_and_simultaneous_independent_writes(self):
        example = row("Cuff", "revise", "planner", "steer", send={
            "caller": "a", "payload": {"message": "Shorten.", "threadId": "child"}})
        self.call("record", itemId="bad", rows={"cuff": example, "other": {}}, error="subject")
        self.assertFalse(self.path.exists())
        def record_one(i):
            self.call("record", itemId=f"item-{i}", rows={str(i): row(str(i), "ready", "planner", "compare")})
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(record_one, range(4)))
        self.assertEqual(len(self.call("show")["rows"]), 4)
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_interrupted_atomic_replace_preserves_previous_revision(self):
        spec = importlib.util.spec_from_file_location("astra_ledger", SCRIPT)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        self.call("record", itemId="before", rows={"cuff": row("Cuff", "ready", "planner", "inspect")})
        before = self.path.read_bytes()
        with patch.object(ledger.os, "replace", side_effect=OSError("fixture interruption")), self.assertRaises(OSError):
            ledger.run(self.home, THREAD, "record", dict(itemId="after", rows={"cuff": row(
                "Cuff", "revise", "planner", "steer", send={"caller": "a", "payload": {"message": "Go", "threadId": "b"}})}))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob(".outcomes-*")), [])


if __name__ == "__main__":
    unittest.main()
