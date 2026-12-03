"""Exercise the installed planner ledger CLI in a disposable T3 home."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "profiles/t3-astra/ledger.py"
THREAD = "mcp:fixture/親"
PINS = dict(workerRevision="profile-v1", workerDigest=sha256(SCRIPT.with_name("WORKER.md").read_bytes()).hexdigest())


def message(position, role="user", source="mobile", text="yes", **fields):
    return {"itemId": f"item-{position}", "position": position, "visibility": "local",
            "type": f"{role}_message", "createdBy": role, "creationSource": source,
            "senderThreadId": None, "sourceThreadId": THREAD, "text": text,
            "textTruncated": False, **fields}


def row(subject, verdict, actor, action, **fields):
    return {"subject": subject, "authority": "owner item-12, approved preview",
            "evidence": f"preview r3, {subject}", "verdict": verdict,
            "question": None, "nextActor": actor, "nextAction": action, "handles": {}, **fields}


class LocalT3:
    """The service keeps receipts by original MCP caller, operation and request ID."""

    def __init__(self):
        self.receipts = {}
        self.workers = []
        self.messages = []

    def send(self, caller, tool, payload):
        key = f"command:mcp:{caller}:{tool}:{payload['clientRequestId']}"
        if key not in self.receipts:
            if tool == "delegate-task":
                number = len(self.workers) + 1
                result = dict(commandId=key, taskId=f"task-{number}", childThreadId=f"child-{number}",
                              next="end turn for the completion wake")
                self.workers.append(payload)
            else:
                result = dict(commandId=key, threadId=payload["threadId"],
                              messageId=key.replace("command:", "message:", 1), runId="run-next")
                self.messages.append(payload)
            self.receipts[key] = result
        return self.receipts[key]


class LedgerTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.env = {**os.environ, "T3CODE_HOME": home.name, "T3CODE_THREAD_ID": THREAD}
        self.path = self.home / "astra-planner" / "threads" / sha256(THREAD.encode()).hexdigest() / "outcomes.json"
        self.t3 = LocalT3()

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
        self.call("approve", row="cuff", version=version, scope="cuff preview", item=message(10))

    def dispatch(self, version, caller="original", **kw):
        return self.call("dispatch", row="cuff", version=version, base="abc", caller=caller,
                         payload={"role": "implementation"}, **PINS, **kw)

    def intent(self):
        version = self.display()
        self.approve(version)
        return self.dispatch(version)

    def test_approval_only_from_ordinary_owner_chat(self):
        # Each case has its own T3 home, the same display, and the exact same answer.
        for source, author, sender, allowed in (
                ("web", "user", None, True), ("mobile", "user", None, True),
                ("mcp", "agent", "sibling", False), ("server", "user", None, False),
                ("mcp", "user", None, False)):
            with self.subTest(source=source, author=author):
                self.env["T3CODE_HOME"] = str(self.home / (source + author))
                version = self.display()
                item = message(10, source=source, createdBy=author, senderThreadId=sender)
                if allowed:
                    self.call("approve", row="cuff", version=version, scope="cuff preview", item=item)
                    send = self.dispatch(version)
                    self.t3.send(send["caller"], send["operation"], send["payload"])
                else:
                    self.call("approve", row="cuff", version=version, scope="cuff", item=item,
                              error="ledger:")
                    self.dispatch(version, error="approval")
                    self.assertFalse(self.call("show")["sends"])
        self.assertEqual(len(self.t3.workers), 2)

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

    def test_original_caller_response_loss_before_and_after_acceptance(self):
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                self.env["T3CODE_HOME"] = str(self.home / str(accepted))
                t3 = LocalT3()
                send = self.intent()
                key = send["payload"]["clientRequestId"]
                stored = self.call("show")["sends"][key]
                self.assertEqual(stored, send)
                self.assertEqual(stored["brief"]["approval"]["version"], stored["brief"]["version"])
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
                    t3.send("original", "delegate-task", send["payload"])  # response dropped
                payload = self.call("replay", request=key, caller="original")
                self.assertEqual(payload, send["payload"])
                receipt = t3.send("original", "delegate-task", payload)
                self.assertEqual(receipt["commandId"], send["commandId"])
                self.call("acknowledge", request=key, receipt=receipt)
                state = self.call("show")
                self.assertEqual(state["rows"]["cuff"]["handles"]["next"], receipt["next"])
                self.assertEqual(state["rows"]["cuff"]["nextActor"], "worker")
                self.call("handover")
                self.call("replay", request=key, caller="original", error="resolved")
                self.assertEqual(len(t3.workers), 1)

    def test_provider_reopen_on_either_side_of_acceptance(self):
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                self.env["T3CODE_HOME"] = str(self.home / str(accepted))
                t3 = LocalT3()
                send = self.intent()
                key = send["payload"]["clientRequestId"]
                if accepted:
                    t3.send("original", "delegate-task", send["payload"])
                self.call("replay", request=key, caller="reopened", error="caller changed")
                self.call("handover", error="unresolved")
                if send["commandId"] in t3.receipts:
                    receipt = t3.receipts[send["commandId"]]
                else:
                    self.assertFalse(t3.workers)
                    self.call("replace_absent", request=key, caller="reopened", absentCommandId=send["commandId"],
                              proof="", error="prove original")
                    replacement = self.call("replace_absent", request=key, caller="reopened",
                                            absentCommandId=send["commandId"],
                                            proof="old caller retired; definitive original receipt lookup absent")
                    new_key = replacement["payload"]["clientRequestId"]
                    self.assertNotEqual(key, new_key)
                    self.assertEqual(replacement["payload"], {**send["payload"], "clientRequestId": new_key})
                    self.call("replay", request=key, caller="original", error="resolved")
                    self.assertEqual(self.call("show")["sends"][key]["replacement"], new_key)
                    key = new_key
                    receipt = t3.send("reopened", "delegate-task", replacement["payload"])
                self.call("acknowledge", request=key, receipt=receipt)
                self.assertEqual(self.call("show")["sends"][key]["receipt"]["childThreadId"], "child-1")
                self.assertEqual(len(t3.workers), 1)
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

    def test_research_commission_uses_worker_pin_and_astra_high(self):
        version = self.display()
        self.approve(version)
        args = dict(row="cuff", version=version, base="reference-r3", caller="original", payload={"role": "research"})
        self.call("dispatch", **args, workerRevision="r0", workerDigest="outdated", error="pins")
        send = self.call("dispatch", **args, **PINS)
        payload = send["payload"]
        self.assertEqual(payload["target"], {"model": "gpt-6.2-astra", "options": {"reasoningEffort": "high"}})
        self.assertNotIn("token_budget", payload["task"])
        self.assertIn(PINS["workerDigest"], payload["task"])

    def test_withdrawn_unaccepted_send_does_not_force_a_dispatch_at_handover(self):
        send = self.intent()
        key = send["payload"]["clientRequestId"]
        args = dict(request=key, absentCommandId=send["commandId"], authority="item-11: stop cuff preview")
        self.call("withdraw_absent", **args, proof="", error="nonacceptance proof")
        self.call("handover", error="unresolved")
        self.call("withdraw_absent", **args, proof="original caller drained; original receipt absent")
        self.call("replay", request=key, caller="original", error="resolved")
        self.call("handover")
        self.assertEqual(self.call("status")[0]["verdict"], "withdrawn")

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
            "caller": "original", "payload": {"message": "Shorten.", "threadId": "child-1"}})}
        disposition = self.call("record", **result, rows=rows)
        key = disposition["cuff"]["sendId"]
        # Each CLI call is a fresh process. No steer was sent before this restart.
        self.assertEqual(self.call("record", **result, rows={}), disposition)
        self.assertEqual(self.call("show")["revision"], 1)
        send = self.call("show")["sends"][key]
        self.call("acknowledge", request=key, receipt={"commandId": "transfer-1"}, error="wrong send receipt")
        receipt = self.t3.send("original", "thread-send", self.call("replay", request=key, caller="original"))
        self.call("acknowledge", request=key, receipt={**receipt, "messageId": "other"},
                  error="this action's message")
        self.assertIsNone(self.call("show")["sends"][key]["receipt"])
        self.call("replay", request=key, caller="reopened", error="caller changed")
        self.call("record", taskId="task-1", resultId="run-terminal-2",
                  rows={"cuff": row("Cuff", "accepted", "planner", "present preview")})
        self.call("acknowledge", request=key, receipt=self.t3.receipts[send["commandId"]])
        self.call("acknowledge", request=key, receipt=receipt)
        self.assertEqual(self.call("record", **result, rows=rows), disposition)
        state = self.call("show")
        self.assertEqual(state["rows"]["cuff"]["verdict"], "accepted")
        self.assertEqual(state["rows"]["cuff"]["nextActor"], "planner")
        self.assertEqual(len(state["events"]), 2)
        self.assertEqual(len(state["sends"]), 1)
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
