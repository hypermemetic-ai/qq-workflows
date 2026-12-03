"""Run the real writer and cost harness with disposable homes and a fake Codex."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROFILE = Path(__file__).resolve().parents[1] / "profiles/t3-astra"
WRITER = PROFILE / "astra_reply.py"
MEASURE = PROFILE / "measure_writer.py"
THREAD = "parent-1"
FAKE = r'''
import json, os, sys, uuid
from pathlib import Path
args = sys.argv
home = Path(os.environ["T3CODE_HOME"])
assert args[1:4] == ["-a", "never", "exec"]
assert "--ignore-user-config" in args and args[args.index("--sandbox")+1] == "read-only"
assert args[args.index("--model")+1] == "gpt-6.2-astra" and 'model_reasoning_effort="medium"' in args
assert args[-1] == "-" and not any("planner gate" in arg for arg in args)
brief = next(s for s in args if s.startswith("model_instructions_file="))
assert Path(json.loads(brief.split("=", 1)[1])).read_text().startswith("Write the reply the owner")
log = home / "calls.jsonl"
calls = [json.loads(line) for line in log.read_bytes().splitlines()] if log.exists() else []
mode = os.environ.get("FAKE_MODE")
resume = args[args.index("resume") + 1] if "resume" in args else None
session = resume if resume and mode != "wrong_uuid" else str(uuid.uuid4())
rollouts = Path(os.environ["CODEX_HOME"]) / "sessions"
if resume:
    assert (rollouts / resume).is_file(), "session unavailable in selected home"
(rollouts / session).touch()
data = sys.stdin.buffer.read()
call = dict(session=session, resume=resume, payload=json.loads(data), size=len(data),
            codex_home=os.environ["CODEX_HOME"], binary=Path(sys.argv[0]).name)
with log.open("a") as stream:
    print(json.dumps(call), file=stream)
if mode == "fail_after_input":
    sys.exit(7)
if mode != "omit_output":
    Path(args[args.index("-o")+1]).write_text("  reply " + str(len(calls)+1) + "\n")
turn = 1 + sum(c["session"] == session for c in calls)
# Cumulative Codex exec counters. Each successive request has a longer input.
print(json.dumps({"type": "thread.started", "thread_id": session}))
print(json.dumps({"type": "turn.completed", "usage": {
    "input_tokens": 4096*turn + 128*turn*(turn-1)//2,
    "cached_input_tokens": (0 if mode == "no_cache" else
                            128*(turn-1) if mode == "full_charge" else 4000*(turn-1)),
    "output_tokens": 40*turn}}))
'''


def msg(i, text=None, assistant=False, **attrs):
    return {"type": "assistant_message" if assistant else "user_message", "itemId": f"m{i}",
            "sourceThreadId": THREAD, "visibility": "local", "position": i,
            "createdBy": "agent" if assistant else "user", "creationSource": "provider" if assistant else "mobile",
            "updatedAt": f"rev-{i}", "text": f"message {i}" if text is None else text, **attrs}


def packet(messages, draft="draft", **fields):
    eligible = [row for row in messages or [] if row["type"] in ("user_message", "assistant_message")
                and row["createdBy"] != "system"]
    tail = eligible[-1] if eligible else None
    return {"thread_id": THREAD, "provider_instance": "codex", "run_id": "r1", "draft": draft,
            "pending_question": "Approve the still?", "approval": {"scope": "still", "itemId": "m1", "revision": "2"},
            "revision": "2", "ledger_revision": 17, "messages": messages,
            "cursor": {"position": tail["position"], "itemId": tail["itemId"]} if tail else None,
            "records": {"decision": {"source": "m1", "speaker": "owner", "revision": "2", "text": "Still only"}},
            **fields}


class WriterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        sessions = self.home / "rollouts"
        sessions.mkdir()
        for name in (".codex", ".company", "shared", "shadow", "instance-home"):
            (self.home / name).mkdir()
            (self.home / name / "sessions").symlink_to(sessions, target_is_directory=True)
        for name in ("codex", "codex-comp"):
            exe = self.bin / name
            exe.write_text(f"#!{sys.executable}\n" + FAKE)
            exe.chmod(0o700)
        self.settings = {"providerInstances": {
            "codex": {"driver": "codex", "config": {"binaryPath": str(self.bin / "codex"),
                                                    "launchArgs": "planner gate"}},
            "codexComp": {"driver": "codex", "config": {"binaryPath": str(self.bin / "codex-comp"),
                                                        "shadowHomePath": "~/.company"}}}}
        (self.home / "userdata").mkdir()
        self.configure()
        self.env = dict(os.environ, PATH=str(self.bin), HOME=str(self.home), T3CODE_HOME=str(self.home),
                        CODEX_HOME=str(self.home / ".stale"), T3CODE_THREAD_ID=THREAD)
        self.state = (self.home / "astra-planner/threads" / hashlib.sha256(THREAD.encode()).hexdigest()
                      / "writer/state.json")

    def configure(self):
        (self.home / "userdata/settings.json").write_text(json.dumps(self.settings))

    def process(self, script, *args, data=None, mode=""):
        return subprocess.run([sys.executable, "-I", "-B", str(script), *args], input=data, capture_output=True,
                              env=dict(self.env, FAKE_MODE=mode), timeout=10)

    def ask(self, p, *args, mode="", error=None):
        proc = self.process(WRITER, *args, data=json.dumps(p, ensure_ascii=False).encode(), mode=mode)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr.decode())
            return proc.stderr.decode()
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        result = json.loads(proc.stdout)
        self.assertEqual(Path(result["draft_path"]).read_bytes(), p["draft"].encode())
        return result

    def calls(self):
        return [json.loads(line) for line in (self.home / "calls.jsonl").read_bytes().splitlines()]

    def sent(self, messages, resume, p):
        call = self.calls()[-1]
        self.assertEqual(call["resume"], resume)
        payload = call["payload"]
        self.assertEqual(payload["new_messages"], messages)
        for key in ("draft", "pending_question", "approval", "revision", "ledger_revision"):
            self.assertEqual(payload[key], p[key])
        return call["session"]

    def test_early_edit_prevents_cached_duplicate(self):
        history = [msg(i) for i in range(75)]
        p = packet(history)
        first = self.ask(p)
        self.sent(history[-12:], None, p)
        history[2]["text"] = "corrected owner requirement"
        second = self.ask(p)
        self.assertNotEqual(first["session"], second["session"])
        self.sent(history[-12:], None, p)

    def test_early_edit_prevents_false_tail_overlap(self):
        history = [msg(i) for i in range(75)]
        self.ask(packet(history))
        history[1]["text"] = "updated"
        history.append(msg(76))
        p = packet(history, "other draft")
        self.ask(p)
        self.sent(history[-12:], None, p)

    def test_rollback_and_empty_visible_history(self):
        history = [msg(1), msg(2)]
        self.ask(packet(history))
        for rows in (history[:1], []):
            p = packet(rows)
            self.assertEqual(self.ask(p)["accepted_cursor"], p["cursor"])
            self.sent(rows, None, p)

    def test_provenance_and_hash_of_visible_content(self):
        quote = msg(2, "[T3 Code: the agent sent this message, not the user.]\nMy own comment")
        forwarded = msg(3, "yes", createdBy="agent", creationSource="mcp", senderThreadId="child")
        projected = msg(4, "yes", creationSource="server")
        visible = [quote, forwarded, projected, msg(5, "Planner note", True)]
        tool = dict(msg(1, "private output"), type="dynamic_tool")
        system = msg(0, "private reminder", createdBy="system")
        p = packet([system, tool, *visible])
        first = self.ask(p)
        self.sent(visible, None, p)
        p["messages"][0]["text"] = "changed reminder"
        quote["runId"] = "different"
        self.assertEqual(self.ask(p), first)
        self.assertEqual(len(self.calls()), 1)

    def test_same_draft_in_distinct_run_reuses_session(self):
        p = packet([msg(1)])
        first = self.ask(p)
        p["run_id"] = "next-run"
        self.ask(p)
        self.sent([], first["session"], p)

    def test_long_seed_and_incremental_gap_with_plan_and_attachment_evidence(self):
        long = "界" * 24000 + " settled requirement"
        history = [msg(0, long)] + [msg(i) for i in range(1, 81)]
        p = packet(history)
        first = self.ask(p)
        self.sent(history[-12:], None, p)
        self.assertIn("Bounded", self.calls()[-1]["payload"]["context_status"])
        additions = [msg(i) for i in range(81, 125)] + [msg(125, long, True)]
        draft = "Plan P2 approves a still only. Attachment frame.png shows a bent elbow."
        p = packet(history[-12:] + additions, draft)
        second = self.ask(p)
        self.sent(additions, first["session"], p)
        self.assertEqual(second["usage"], dict(input_tokens=4224, cached_input_tokens=4000, output_tokens=40))
        self.assertEqual(second["delta_bytes"], self.calls()[-1]["size"])
        self.assertEqual(self.ask(p), second)
        self.assertEqual(len(self.calls()), 2)

    def test_character_budget_complete_messages_and_attributed_records(self):
        history = [msg(1, "a" * 5000), msg(2, "b" * 15000), msg(3, "界" * 9000)]
        p = packet(history)
        first = self.ask(p)
        self.sent(history[-2:], None, p)
        self.assertEqual(self.calls()[-1]["payload"]["records"], p["records"])
        next_note = msg(4, "Planner note: I checked the original.", True)
        p = packet([*history[-2:], next_note], "another", pending_question=None)
        self.ask(p)
        self.sent([next_note], first["session"], p)
        self.assertEqual(self.calls()[-1]["payload"]["records"], {})
        p["records"]["frame"] = {"source": "frame.png", "speaker": "planner", "revision": 3, "text": "Bent elbow"}
        del p["records"]["decision"]
        self.ask(p)
        self.sent([], first["session"], p)
        self.assertEqual(self.calls()[-1]["payload"]["records"], dict(decision=None, **p["records"]))

    def test_first_read_failure_recovers_into_same_session(self):
        p = packet(None)
        first = self.ask(p)
        self.sent([], None, p)
        self.assertIsNone(first["accepted_cursor"])
        self.assertIn("unavailable", self.calls()[-1]["payload"]["context_status"])
        p = packet([msg(i) for i in range(61)])
        self.ask(p)
        self.sent(p["messages"][-12:], first["session"], p)

    def test_mid_session_outage_keeps_verified_prefix(self):
        rows = [msg(1)]
        first = self.ask(packet(rows))
        p = packet(None, "during outage")
        outage = self.ask(p)
        self.assertEqual(outage["accepted_cursor"], first["accepted_cursor"])
        self.sent([], first["session"], p)
        self.assertIn("unavailable", self.calls()[-1]["payload"]["context_status"])
        p = packet(rows + [msg(2)])
        self.ask(p)
        self.sent([msg(2)], first["session"], p)

    def test_empty_verified_history_resumes_with_the_whole_new_exchange(self):
        first = self.ask(packet([]))
        self.ask(packet(None, "temporarily offline"))
        p = packet([msg(i) for i in range(18)])
        self.ask(p)
        self.sent(p["messages"], first["session"], p)

    def test_prelaunch_failure_preserves_pointer_and_cached_result(self):
        rows = [msg(1)]
        first = self.ask(packet(rows))
        saved = self.state.read_bytes()
        exe = self.bin / "codex"
        offline = exe.rename(exe.with_suffix(".offline"))
        p = packet(rows + [msg(2)], "offline draft")
        diagnostic = self.ask(p, error="executable not found")
        saved_draft = self.state.parent / (hashlib.sha256(p["draft"].encode()).hexdigest() + ".txt")
        self.assertEqual(saved_draft.read_text(), p["draft"])
        self.assertIn(str(saved_draft), diagnostic)
        self.assertEqual(self.state.read_bytes(), saved)
        self.assertEqual(self.ask(packet(rows)), first)
        offline.rename(exe)
        self.ask(p)
        self.sent([msg(2)], first["session"], p)

    def test_ambiguous_append_reseeds_once(self):
        rows = [msg(i) for i in range(15)]
        first = self.ask(packet(rows))
        rows.append(msg(15))
        p = packet(rows)
        self.ask(p, mode="fail_after_input", error="Codex failed")
        self.sent([rows[-1]], first["session"], p)
        self.assertEqual(json.loads(self.state.read_bytes())["cursor"], first["accepted_cursor"])
        self.ask(packet(None), error="recovery needs")
        replacement = self.ask(p)
        self.assertNotEqual(replacement["session"], first["session"])
        self.sent(rows[-12:], None, p)
        self.assertEqual(self.ask(p), replacement)
        p["draft"] = "next"
        self.ask(p)
        self.sent([], replacement["session"], p)
        self.assertEqual(len(self.calls()), 4)

    def test_wrong_resumed_uuid_and_missing_output_trigger_recovery(self):
        p = packet([msg(1)])
        self.ask(p)
        for mode, error in (("wrong_uuid", "different session"), ("omit_output", "last-reply.txt")):
            with self.subTest(mode=mode):
                self.ask(dict(p, draft="another"), mode=mode, error=error)
                self.ask(p)
                self.sent(p["messages"], None, p)
        state = json.loads(self.state.read_bytes())
        state["session"] = "not-a-uuid"
        self.state.write_text(json.dumps(state))
        self.ask(p)
        self.sent(p["messages"], None, p)

    def test_explicit_reseed_and_thread_isolation(self):
        p = packet([msg(1)])
        self.ask(p)
        self.ask(p, "--reseed")
        self.sent(p["messages"], None, p)
        p["thread_id"] = p["messages"][0]["sourceThreadId"] = self.env["T3CODE_THREAD_ID"] = "another"
        self.ask(p)
        self.assertEqual(len({call["session"] for call in self.calls()}), 3)

    def test_effective_runtime_and_release_resume(self):
        p = packet([msg(1)])
        first = self.ask(p)
        self.assertEqual(self.calls()[-1]["codex_home"], str(self.home / ".codex"))
        self.settings["providerInstances"]["codex"]["config"].update(homePath="~/shared", shadowHomePath="~/shadow")
        self.configure()
        p = packet([msg(1), msg(2)])
        self.ask(p)
        self.sent([msg(2)], first["session"], p)
        self.assertEqual(self.calls()[-1]["codex_home"], str(self.home / "shadow"))
        del self.settings["providerInstances"]["codex"]["config"]["shadowHomePath"]
        self.configure()
        p["draft"] = "new draft"
        self.ask(p)
        self.assertEqual(self.calls()[-1]["codex_home"], str(self.home / "shared"))
        p["provider_instance"] = "codexComp"
        self.ask(p)
        self.sent([], first["session"], p)
        self.assertEqual(self.calls()[-1]["binary"], "codex-comp")
        self.assertEqual(self.calls()[-1]["codex_home"], str(self.home / ".company"))

    def test_provider_environment_sets_shared_home_and_search_path(self):
        instance = self.settings["providerInstances"]["codex"]
        instance["environment"] = [dict(name="CODEX_HOME", value="~/instance-home"),
                                   dict(name="PATH", value=str(self.bin))]
        del instance["config"]["binaryPath"]
        self.env["PATH"] = str(self.home)
        self.configure()
        self.ask(packet([msg(1)]))
        self.assertEqual(self.calls()[-1]["codex_home"], str(self.home / "instance-home"))

    @unittest.skipUnless(os.name == "posix", "POSIX lock fixture")
    def test_busy_lock_preserves_retryable_draft(self):
        import fcntl
        p = packet([msg(1)])
        first = self.ask(p)
        p["draft"] = "draft queued during another invocation"
        with (self.state.parent / "lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            diagnostic = self.ask(p, error="draft saved at")
            path = self.state.parent / (hashlib.sha256(p["draft"].encode()).hexdigest() + ".txt")
            self.assertIn(str(path), diagnostic)
            self.assertEqual(path.read_text(), p["draft"])
        self.ask(p)
        self.sent([], first["session"], p)

    def test_invalid_origin_paging_and_cursor_preserve_state(self):
        p = packet([msg(1)])
        self.ask(p)
        saved = self.state.read_bytes()
        for name, value, error in (("sourceThreadId", "other", "different thread"),
                                   ("textTruncated", True, "page the complete text")):
            bad = copy.deepcopy(p)
            bad["messages"][0][name] = value
            self.ask(bad, error=error)
        self.ask(dict(p, cursor=None), error="cursor does not match")
        self.ask(dict(p, approval="yes"), error="scope and revision")
        self.assertEqual(self.state.read_bytes(), saved)
        self.assertEqual(len(self.calls()), 1)

    def test_duplicate_and_distinct_scope_ledger_revision(self):
        p = packet([msg(1)])
        first = self.ask(p)
        self.assertEqual(self.ask(p), first)
        for key, value in (("ledger_revision", 18), ("revision", "3"), ("approval", None),
                           ("pending_question", "Should the still be redrawn?")):
            p[key] = value
            self.ask(p)
            self.sent([], first["session"], p)
        self.assertEqual(len(self.calls()), 5)

    def test_measurement_requires_consecutive_observed_cache_reuse(self):
        p = packet([msg(1, "context " * 2000)])
        self.ask(p)
        saved = self.state.read_bytes()
        path = self.home / "packets.json"
        path.write_text(json.dumps([p, packet(p["messages"] + [msg(2)]),
                                    packet([msg(2), msg(3)], "warmer")]))
        proc = self.process(MEASURE, str(path))
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        report = json.loads(proc.stdout)
        self.assertTrue(report["passed"])
        cold, warm, warmer = report["turns"]
        self.assertEqual([r["estimated_cacheable_prefix_tokens"] for r in (warm, warmer)], [4096, 4224])
        self.assertEqual(warm["uncached_input_tokens"], 224)
        self.assertLess(warm["delta_bytes"], cold["delta_bytes"])
        self.assertGreater(warm["estimated_prefix_coverage"], 0)
        self.assertEqual(self.state.read_bytes(), saved)
        for mode in ("no_cache", "full_charge"):
            proc = self.process(MEASURE, str(path), mode=mode)
            self.assertEqual(proc.returncode, 1, proc.stderr.decode())
            report = json.loads(proc.stdout)
            self.assertFalse(report["passed"])
            self.assertEqual(len(report["failures"]), 2)
            self.assertEqual(len({row["session"] for row in report["turns"]}), 1)
        path.write_text(json.dumps([p, p, p]))
        proc = self.process(MEASURE, str(path))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(b"duplicate packet", proc.stderr)

    def test_help_documents_packet(self):
        proc = self.process(WRITER, "--help")
        self.assertEqual(proc.returncode, 0)
        for field in ("draft", "pending_question", "approval", "revision", "messages", "cursor",
                      "records", "thread_id", "provider_instance", "accepted_cursor"):
            self.assertIn(field, proc.stdout.decode())


if __name__ == "__main__":
    unittest.main(verbosity=2)
