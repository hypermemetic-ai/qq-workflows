"""Regression coverage for private seat routing and recoverable case intake."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timezone
import asyncio
import hashlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect/scripts/workflow_support.py"
spec = importlib.util.spec_from_file_location("workflow_support", path)
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)
spec = importlib.util.spec_from_file_location("hooks", path.parents[3] / "scripts/install-workflow-hooks.py")
hooks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hooks)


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
            CREATE TABLE orchestration_v2_projection_threads(thread_id,deleted_at,payload_json,active_provider_thread_id,
                                                              archived_at,provider_instance_id,project_id);
            CREATE TABLE orchestration_v2_projection_provider_threads(thread_id,payload_json,provider_thread_id,
                                                                       provider_instance_id);
            CREATE TABLE orchestration_v2_projection_messages(thread_id,message_id,role,created_at,payload_json);
        """)
        for child, rel in (("child","subagent"), ("other","fork")):
            self.db.execute("""INSERT INTO orchestration_v2_projection_threads(thread_id,payload_json,active_provider_thread_id)
                               VALUES (?,?,'provider')""",
                            (child,json.dumps({"lineage":{"parentThreadId":"a","relationshipToParent":rel}})))
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('child',?,'provider',NULL)",
                        (json.dumps({"nativeThreadRef":{"nativeId":"native","strength":"strong"}}),))
        self.db.commit()

    def test_question_selects_pinned_evidence_for_active_lead_even_after_deduplication(self):
        item = self.home / "comparison"
        item.write_text("Observed nearby exception")
        card = dict(when=[["post", "options"], ["opening move"]], follow=[["that reply"]],
                    summary="Compare options", path=str(item), sha256=hashlib.sha256(item.read_bytes()).hexdigest())
        self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('a',NULL,'{}','p',NULL,'c','project')")
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('a',?,'p','c')",
                        (json.dumps({"nativeThreadRef": {"nativeId": "live", "strength": "strong"}}),))
        self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('a','last','assistant',1,?)",
                        (json.dumps({"text": "Opening move."}),))
        self.db.commit()
        (self.home / "userdata/settings.json").write_text(json.dumps({"providerInstances": {"c": {"driver": "codex"}}}))
        profile = {"projectAdvisors": {"scratchProject": "scratch", "passages": []}}
        self.config.update(architectProfile=profile, decisionCards={"a": [card]})
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        event = dict(session_id="live", hook_event_name="UserPromptSubmit", prompt="Options post hit?")
        def see(**kwargs):
            return support.hook_output(self.home, "a", {**event, **kwargs})
        for change in ({}, {}, {"prompt": "That reply?"}, {"prompt": "OPENING move"}):
            self.assertIn("Observed nearby exception", see(**change))
        for change in ({"prompt": "Post the review"}, {"prompt": "[T3 Code: peer] Opening move"},
                       {"hook_event_name": "SessionStart", "source": "compact"}, {"session_id": "old"}):
            self.assertNotIn("Observed nearby exception", see(**change))
        self.assertNotIn("Observed nearby exception", support.hook_output(self.home, None, dict(event, session_id="native")))
        self.assertIn("Observed nearby exception", see())
        self.assertNotIn("current rule", see())
        item.write_text("replacement")
        self.assertIn("unavailable", see())
        self.assertNotIn("replacement", see())
        item.unlink()
        self.assertIn("unavailable", see())

    def test_evidence_retrieval_keeps_complete_contrasts_within_budget(self):
        card = dict(when=[["test"]], summary="index", path=str(self.doc),
                    sha256=hashlib.sha256(self.doc.read_bytes()).hexdigest())
        self.assertEqual("", support.decision_evidence([card], "testing"))
        self.assertEqual("", support.decision_evidence([card], "test", budget=3))
        self.assertEqual(f"index\n{self.doc}", support.decision_evidence([card], "test", budget=len(str(self.doc))+6))
        other = dict(card, summary="index two")
        pair = support.decision_evidence([card, other], "test")
        self.assertIn("index two", pair)
        self.assertNotIn("current rule", pair)

    def test_a_long_disclosure_is_delivered_and_flagged_on_inspection(self):
        self.doc.write_text("start\n" + "x" * 9000 + "\nend")
        delivered = support.hook_context(self.home, "a", {"session_id": "", "hook_event_name": "UserPromptSubmit"})
        self.assertIn("x" * 9000, delivered)
        self.assertIn("x" * 9000, support.render(self.home, "a"))
        with self.assertRaisesRegex(ValueError, "over 8000"):
            support.render(self.home, "a", strict=True)

    def test_installed_registry_access_check(self):
        script = self.home / "claude-architect/.claude/skills/t3-openspec-architect/scripts/workflow_support.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(path, script)
        self.config["seats"]["a"][0]["seatOnly"] = True
        private = self.home / "private"
        private.write_text("start\nadvisor only\nend")
        self.config["seats"]["a"].append(dict(self.config["seats"]["a"][0], scope="Private",
                                               path=str(private), draftCheck="advisorOnly"))
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        installer = path.parents[3] / "scripts/install-workflow-hooks.py"
        command = [sys.executable, "-I", str(installer), "--check-access"]
        env = {**os.environ, "T3CODE_HOME": str(self.home)}
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        if os.name == "nt":
            import ctypes
            if ctypes.windll.shell32.IsUserAnAdmin():
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ordinary T3 user session", result.stderr)
                return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([p.name for p in (self.home / "workflow-support").iterdir()], ["registry.json"])
        self.assertNotIn("advisor only",support.render(self.home,"a",inbox_summary=True,strict=True))
        private.unlink()
        self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)
        private.write_text("start\nadvisor only\nend")
        self.doc.unlink()
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not restore", result.stderr)
        (self.home / "workflow-support/registry.json").unlink()
        result = subprocess.run([sys.executable, "-I", str(script), "route"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("workflow registry missing", result.stderr)

    def test_claude_delegate_cannot_inherit_or_request_opus(self):
        event = {"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__delegate_task"}
        for role in ("review", "implementation"):
            for target in (None, {"model": "claude-opus-5-5", "providerInstanceId": "claudeAgent"},
                           {"model": "gpt-6.3-astra", "providerInstanceId": "claudeAgent"}):
                event["tool_input"] = {"role": role, "target": target}
                result = support.delegate_guard(event)["hookSpecificOutput"]
                self.assertEqual("deny", result["permissionDecision"])
                self.assertIn("gpt-6.3-astra", result["permissionDecisionReason"])
            event["tool_input"]["target"] = {"model": "gpt-6.3-astra", "providerInstanceId": "codex"}
            self.assertIsNone(support.delegate_guard(event))
        self.assertIsNone(support.delegate_guard({"tool_name": "mcp__t3-code__t3_thread_send"}))

    def test_routed_fable_delegation_requires_the_configured_active_parent(self):
        fable = {"providerInstanceId": "claudeAgent", "model": "claude-fable-5-2"}
        astra = {"providerInstanceId": "codex", "model": "gpt-6.3-astra"}
        allowed = {}

        def add_parent(thread, *, project="art", instance="claudeAgent", model=fable["model"],
                       archived=None, deleted=None, native=None, **payload):
            allowed[thread] = "art"
            payload["modelSelection"] = {"model": model}
            session = thread + "-session" if native is None else native
            ref = {"nativeThreadRef": {"nativeId": session, "strength": "strong"}}
            self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,?,?,?,?,?,?)",
                            (thread, deleted, json.dumps(payload), thread, archived, instance, project))
            self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?,?,?,?)",
                            (thread, json.dumps(ref), thread, instance))

        add_parent("lead")
        add_parent("fable-only")
        add_parent("unrelated")
        del allowed["unrelated"]
        add_parent("moved", project="elsewhere")
        add_parent("worker", lineage={"parentThreadId": "lead", "relationshipToParent": "subagent"})
        add_parent("delegated", delegatedFrom={"threadId": "lead"})
        add_parent("direct", instance="direct")
        add_parent("opus", model="claude-opus-5-5")
        add_parent("archived", archived="now")
        add_parent("deleted", deleted="now")
        add_parent("unbound", native="")
        self.db.execute("""INSERT INTO orchestration_v2_projection_provider_threads
                           VALUES ('lead',?,'old','claudeAgent')""",
                        (json.dumps({"nativeThreadRef": {"nativeId": "old-session", "strength": "strong"}}),))
        self.db.commit()

        def hook(thread="lead", target=fable, session=None, task="Review the board."):
            event = {"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__delegate_task",
                     "session_id": thread + "-session" if session is None else session,
                     "tool_input": {"target": target, "task": task}}
            result = subprocess.run([sys.executable, "-I", str(path), "hook"], input=json.dumps(event),
                                    capture_output=True, text=True, env={**os.environ, "T3CODE_HOME": str(self.home),
                                                                       "T3CODE_THREAD_ID": thread})
            self.assertEqual(result.returncode, 0, result.stderr)
            if result.stdout:
                decision = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual("deny", decision["permissionDecision"])
                return decision["permissionDecisionReason"]

        self.assertTrue(hook())  # No exception configured.
        self.config["architectProfile"] = {"routedFableDelegates": allowed,
                                           "routedFableOnly": ["fable-only", "unrelated", "moved"]}
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        for thread in ("unrelated", "moved", "worker", "delegated", "direct", "opus",
                       "archived", "deleted", "unbound"):
            with self.subTest(thread=thread):
                self.assertTrue(hook(thread))
        self.assertTrue(hook("unrelated", session="lead-session"))
        self.assertTrue(hook("unbound", session=""))
        for session in ("", "old-session", "unrelated-session"):
            with self.subTest(session=session):
                self.assertTrue(hook(session=session))
        for target in (None, {"model": fable["model"]}, {"providerInstanceId": "claudeAgent"},
                       dict(fable, providerInstanceId="direct"), dict(fable, model="claude-opus-5-5"),
                       dict(fable, driverKind="codex")):
            for thread in ("lead", "fable-only"):
                with self.subTest(thread=thread, target=target):
                    self.assertTrue(hook(thread, target))
        self.assertIsNone(hook("unrelated", target=astra))
        self.assertIsNone(hook("lead", target=astra))
        self.assertIsNone(hook())
        self.assertIsNone(hook("fable-only"))
        reason = hook("fable-only", astra)
        self.assertIsNotNone(reason)
        self.assertIn(fable["model"], reason)
        self.assertIn(fable["providerInstanceId"], reason)
        self.assertNotIn(astra["model"], reason)
        ahead = datetime.now(timezone.utc) + __import__("datetime").timedelta(minutes=9)
        self.assertIn(f"{ahead:%H:%M}Z", hook(task=f"Dispatched {ahead:%H:%M}Z: review the board."))

    def test_a_worker_instruction_with_a_time_ahead_is_not_sent(self):
        now = datetime(2026, 12, 11, 6, 23, 30, tzinfo=timezone.utc)
        send = {"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__t3_thread_send",
                "tool_input": {"threadId": "t", "message": "Models, 2026-12-11 06:33Z. Steer: use the new board."}}
        decision = support.stamp_guard(send, now)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn("06:33Z", decision["permissionDecisionReason"])
        send["tool_input"]["message"] = "Models, 2026-12-11 06:23Z. Steer: report by 06:45Z."
        self.assertIsNone(support.stamp_guard(send, now))
        self.assertIsNone(support.stamp_guard({"hook_event_name": "PreToolUse", "tool_input": {"threadId": "t"}}, now))
        # Through the hook entry point: the refusal is printed, and nothing else runs.
        ahead = (datetime.now(timezone.utc).replace(second=0) + __import__("datetime").timedelta(minutes=9))
        event = {"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__delegate_task",
                 "tool_input": {"task": f"Dispatched {ahead:%H:%M}Z: build the board.",
                                "target": {"model": "gpt-6.3-astra", "providerInstanceId": "codex"}}}
        result = subprocess.run([sys.executable, "-I", str(path), "hook"], input=json.dumps(event), text=True,
                                capture_output=True, env={**os.environ, "T3CODE_HOME": str(self.home)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_hook_check_preserves_logical_home_and_checks_the_selected_route(self):
        old, active = self.home / "old", self.home / "new"
        command = "py workflow_support.py hook"
        with redirect_stdout(io.StringIO()):
            hooks.install(old / "hooks.json", command, False)
        active.mkdir()
        (active / "hooks.json").symlink_to(old / "hooks.json")
        before = (old / "hooks.json").read_bytes()
        events = [("sessionStart", hooks.SESSION_MATCHER), ("userPromptSubmit", None)]

        def trusted(folder):
            return [dict(eventName=e, matcher=m, sourcePath=str(folder / "hooks.json"),
                         command=command, enabled=True, trustStatus="trusted") for e, m in events]

        for field in ("homePath", "shadowHomePath"):
            config = {field: str(active), "binaryPath": "route-codex"}
            settings = {"providerInstances": {"codex": {"config": config}}}
            (self.home / "userdata/settings.json").write_text(json.dumps(settings))
            for change, error in [({"trustStatus": "untrusted"}, "untrusted"), ({"enabled": False}, "disabled"),
                                  ({"command": "other"}, "has 0 matching"), ({"matcher": "partial"}, "has 0 matching"),
                                  ({"sourcePath": str(old / "hooks.json")}, "has 0 matching"), ({}, None)]:
                current = trusted(active)
                current[1].update(change)
                with self.subTest(field=field, change=change), patch.object(hooks, "codex_hooks",
                        side_effect=[current, trusted(old)]) as probe, redirect_stdout(io.StringIO()):
                    if error:
                        with self.assertRaisesRegex(ValueError, "new.*userPromptSubmit " + error):
                            asyncio.run(hooks.check_codex(self.home, [old], command))
                        probe.assert_awaited_once_with("route-codex", active)
                    else:
                        asyncio.run(hooks.check_codex(self.home, [old, active], command))
                        self.assertEqual([call.args[1] for call in probe.await_args_list], [active, old])
        self.assertEqual((active / "hooks.json").read_bytes(), before)
        self.assertTrue((active / "hooks.json").is_symlink())

    def test_hook_installer_adds_the_owner_notes_entry_to_claude_only(self):
        claude, codex = self.home / "claude/settings.json", self.home / "codex/hooks.json"
        claude.parent.mkdir()
        claude.write_text(json.dumps({"model": "kept"}))
        out = io.StringIO()
        with redirect_stdout(out):
            with self.assertRaisesRegex(ValueError, "absent"):
                hooks.install(claude, "py workflow_support.py hook", True, "py owner_notes.py hook")
            hooks.install(claude, "py workflow_support.py hook", False, "py owner_notes.py hook")
            hooks.install(codex, "py workflow_support.py hook", False)
            hooks.install(claude, "py workflow_support.py hook", True, "py owner_notes.py hook")
        settings = json.loads(claude.read_text())
        self.assertEqual(settings["model"], "kept")
        self.assertEqual(settings["hooks"]["SessionStart"], [
            {"matcher": "^(startup|resume|compact|fork|clear)$",
             "hooks": [{"type": "command", "command": "py workflow_support.py hook", "timeout": 5}]},
            {"matcher": "^compact$", "hooks": [{"type": "command", "command": "py owner_notes.py hook", "timeout": 5}]}])
        self.assertEqual(len(settings["hooks"]["UserPromptSubmit"]), 1)
        self.assertNotIn("owner_notes", codex.read_text())
        self.assertNotIn("PreToolUse", settings["hooks"])
        # Claude's install adds the send-time guard once; Codex never gets it.
        with redirect_stdout(out):
            for _ in range(2):
                hooks.install(claude, "py workflow_support.py hook", False, "py owner_notes.py hook", stamp_guard=True)
        self.assertEqual(json.loads(claude.read_text())["hooks"]["PreToolUse"], [
            {"matcher": hooks.SEND_TOOLS, "hooks": [{"type": "command", "command": "py workflow_support.py hook",
                                                     "timeout": 5}]}])
        self.assertNotIn("PreToolUse", codex.read_text())
        settings = json.loads(claude.read_text())
        del settings["hooks"]["PreToolUse"]
        claude.write_text(json.dumps(settings))
        # An older install gains the new entry; a different owner-notes hook is left for review.
        settings["hooks"]["SessionStart"].pop()
        claude.write_text(json.dumps(settings))
        with redirect_stdout(out):
            hooks.install(claude, "py workflow_support.py hook", False, "py owner_notes.py hook")
        self.assertEqual(len(json.loads(claude.read_text())["hooks"]["SessionStart"]), 2)
        with self.assertRaisesRegex(ValueError, "owner_notes.py"):
            hooks.install(claude, "py workflow_support.py hook", False, "other owner_notes.py hook")
        # The worker watch is added to both events, once.
        with redirect_stdout(out):
            for _ in range(2):
                hooks.install(claude, "py workflow_support.py hook", False, "py owner_notes.py hook",
                              "py worker_watch.py hook")
        added = json.loads(claude.read_text())["hooks"]
        watch = {"type": "command", "command": "py worker_watch.py hook", "timeout": 5}
        self.assertEqual(added["SessionStart"][2], {"matcher": "^(startup|resume|compact|fork|clear)$", "hooks": [watch]})
        self.assertEqual(added["UserPromptSubmit"][1:], [{"hooks": [watch]}])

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

    def test_native_workflows_gets_state_once_without_replaying_standing_policy(self):
        codex = self.home / "codex"
        codex.mkdir()
        global_file = codex / "AGENTS.md"
        global_file.write_text("Standing advisor\nDelegation\nStorage")
        def policy(name):
            return dict(path=str(global_file), start=name, end=name, scope=name)
        profile = {"delegation":policy("Delegation"),
                   "projectAdvisors":{"scratchProject":"scratch","passages":[policy("Standing advisor")]}}
        self.config["architectProfile"] = profile
        seats = self.config["seats"]
        seats["a"].append(policy("Storage"))
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        (self.home / "userdata/settings.json").write_text(json.dumps({"providerInstances":{"primary":{"driver":"codex"}}}))
        for name, project in [("qq",support.WORKFLOWS_PROJECT), ("a","art")]:
            self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,NULL,'{}',?,NULL,'primary',?)",
                            (name,name,project))
            ref = dict(driver="codex", nativeId=name, strength="strong")
            self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?,?,?,'primary')",
                            (name,json.dumps({"nativeThreadRef":ref}),name))
        self.add_case("unresolved")
        event = dict(session_id="qq", hook_event_name="UserPromptSubmit")
        with patch.dict(os.environ, CODEX_HOME=str(codex)):
            for source in ("startup", "compact", "resume"):
                result = support.hook_output(self.home, None, dict(event, hook_event_name="SessionStart", source=source))
                self.assertTrue(result.startswith("1 open workflow case(s), oldest received 1. Details via "))
                self.assertEqual(len(result.splitlines()), 3)
                self.assertTrue(result.splitlines()[-1].startswith("Clock at this prompt:"))
                self.assertEqual("", support.hook_context(self.home, None, event))
            self.add_case("new")
            self.assertTrue(support.hook_context(self.home,None,event).startswith("2 open workflow case(s), oldest received 1."))
            # A method already supplied to the session counts as neither
            # a second lifecycle passage nor a hook receipt for adoption.
            with self.assertRaisesRegex(ValueError, "no delivered passage"):
                support.hook_evidence(self.home,self.config,self.db,"qq",str(global_file),"Delegation")
            self.assertEqual(support.architect_binding(self.home,self.db,"qq","qq",profile),
                             ("advice", [policy("Standing advisor")]))
            spec = importlib.util.spec_from_file_location("astra", path.with_name("astra_reply.py"))
            astra = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(astra)
            reporter = astra.CaseReporter.for_parent(self.home,"qq")
            self.assertTrue(reporter.local_only and reporter.advice_only)
            self.assertEqual(support.render(self.home,"a",inbox_summary=True), support.passage(seats["a"][0]))
            self.assertIn("Storage", support.render(self.home,"a"))
            seats["qq"].append(dict(seats["a"][0], scope="New evidence", seatOnly=True))
            (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
            self.assertIn("New evidence", support.hook_context(self.home, None, event))
            self.db.execute("""UPDATE orchestration_v2_projection_provider_threads
                      SET payload_json=json_set(payload_json,'$.nativeThreadRef.driver','claudeAgent') WHERE thread_id='a'""")
            self.db.commit()
            self.assertIn("Storage", support.render(self.home,"a",inbox_summary=True))
            # Keep fallback guidance if a different or absent file wins discovery.
            (codex / "AGENTS.override.md").write_text("Different guidance")
            self.assertIn("Delegation", support.render(self.home,"qq",inbox_summary=True))
            (codex / "AGENTS.override.md").unlink()
            global_file.write_text("Standing advisor\nStorage")
            with self.assertRaisesRegex(ValueError, "Delegation"):
                support.render(self.home,"qq",inbox_summary=True,strict=True)
            global_file.unlink()
            self.assertIn("decision unavailable", support.render(self.home,"qq",inbox_summary=True))

    def test_every_prompt_of_a_seat_or_its_worker_carries_the_time_last(self):
        now = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
        line = "Clock at this prompt: 2026-01-02 03:04 UTC."
        event = {"session_id": "native", "hook_event_name": "UserPromptSubmit"}
        first = support.hook_output(self.home, None, event, now)
        self.assertIn("current rule", first)
        self.assertTrue(first.endswith("\n\n" + line))
        self.assertEqual(line, support.hook_output(self.home, None, event, now))
        self.assertEqual(line, support.clock(self.home, "a", "", now))
        self.assertEqual("", support.clock(self.home, "elsewhere", "", now))
        self.assertEqual("", support.clock(self.home, None, "", now))

    def test_changed_method_refreshes_short_route(self):
        method = self.home / "maker.md"
        method.write_text("original detailed procedure")
        self.config["seats"]["a"][0]["methods"] = [str(method)]
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        event = {"session_id": "native", "hook_event_name": "UserPromptSubmit"}
        first = support.hook_context(self.home, None, event)
        method.write_text("revised detailed procedure")
        updated = support.hook_context(self.home, None, event)
        self.assertIn(str(method), updated)
        self.assertNotEqual(first, updated)
        self.assertNotIn(method.read_text(), updated)
        self.assertEqual("", support.hook_context(self.home, None, event))
        self.assertEqual("", support.render(self.home, "b"))
        method.unlink()
        self.assertIn("unavailable", support.hook_context(self.home, None, event))

    def test_architect_profile_follows_active_parent_only(self):
        self.db.executescript("""
            UPDATE orchestration_v2_projection_threads SET provider_instance_id='direct', project_id='art';
            UPDATE orchestration_v2_projection_provider_threads SET provider_instance_id='direct';
        """)
        native = {"nativeThreadRef": {"nativeId": "parent-session", "strength": "strong"}}
        self.db.execute("""INSERT INTO orchestration_v2_projection_threads
            VALUES ('parent',NULL,'{}','parent-native',NULL,'direct','art')""")
        self.db.execute("""INSERT INTO orchestration_v2_projection_provider_threads
            VALUES ('parent',?,'parent-native','direct')""", (json.dumps(native),))
        self.db.commit()
        settings = {"providerInstances": {"direct": {"driver": "claudeAgent", "config": {
            "launchArgs": f'--append-system-prompt-file "{self.doc.as_posix()}"'}}}}
        (self.home / "userdata/settings.json").write_text(json.dumps(settings))
        parent = dict(self.config["seats"]["a"][0], scope="Parent only")
        self.config["architectProfile"] = {"path": str(self.doc), "passages": [parent],
                                           "excludedProjects": ["excluded"]}
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        event = {"session_id": "parent-session", "hook_event_name": "UserPromptSubmit"}
        self.assertIn("Parent only", support.hook_context(self.home, None, event))
        self.assertEqual("", support.hook_context(self.home, None, event))
        self.assertIn("Parent only", support.hook_context(self.home, None,
                      {**event, "hook_event_name": "SessionStart", "source": "compact"}))
        self.assertNotIn("Parent only", support.render(self.home, "parent"))
        self.assertNotIn("Parent only", support.render(self.home, "child", inbox_summary=True))
        self.db.execute("UPDATE orchestration_v2_projection_threads SET project_id='excluded' WHERE thread_id='parent'")
        self.db.commit()
        self.assertEqual("", support.render(self.home, "parent", inbox_summary=True))
        self.db.execute("UPDATE orchestration_v2_projection_threads SET project_id='art', provider_instance_id='codex' WHERE thread_id='parent'")
        self.db.commit()
        self.assertNotIn("Parent only", support.hook_context(self.home, None, event))

    def test_ordinary_parent_receives_delegation_change_without_becoming_an_advisor(self):
        self.db.executescript("""
            INSERT INTO orchestration_v2_projection_threads
              VALUES ('sound',NULL,'{}','s',NULL,'codex','art');
            INSERT INTO orchestration_v2_projection_provider_threads
              VALUES ('sound','{"nativeThreadRef":{"nativeId":"ss","strength":"strong"}}','s','codex');
            UPDATE orchestration_v2_projection_provider_threads SET provider_instance_id='codex';
            UPDATE orchestration_v2_projection_threads SET provider_instance_id='codex',project_id='art';
        """)
        self.db.commit()
        (self.home / "userdata/settings.json").write_text(json.dumps({
            "providerInstances":{"codex":{"driver":"codex"}}}))
        source = dict(self.config["seats"]["a"][0], scope="Delegation")
        profile = {"delegation": source}
        self.config["architectProfile"] = profile
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        event = {"session_id":"ss", "hook_event_name":"UserPromptSubmit"}
        self.assertIn("current rule", support.hook_context(self.home, None, event))
        self.doc.write_text("start\nAstra for reviewers\nend")
        self.assertIn("Astra for reviewers", support.hook_context(self.home, None, event))
        self.assertEqual("", support.hook_context(self.home, None, event))
        for source in ("compact", "resume"):
            self.assertIn("Astra for reviewers", support.hook_context(self.home, None,
                          {**event, "hook_event_name":"SessionStart", "source":source}))
        self.assertEqual((None, []), support.architect_binding(self.home,self.db,"sound","ss",profile))
        self.assertNotIn("Delegation", support.render(self.home,"child",inbox_summary=True))
        self.assertNotIn("Delegation", support.render(self.home,"sound","old",inbox_summary=True))
        self.assertEqual("", support.render(self.home,"sound"))

    def test_advice_follows_project_leads_across_handoffs_without_thread_registration(self):
        self.db.executescript("""
            UPDATE orchestration_v2_projection_threads SET provider_instance_id='codex',project_id='design';
            UPDATE orchestration_v2_projection_provider_threads SET provider_instance_id='codex';
        """)
        for thread, project in (("design","design"), ("second","design"), ("new","new-project"),
                                ("scratch","scratch"), ("held","excluded"), ("qq","support")):
            self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,NULL,'{}',?,NULL,'codex',?)",
                            (thread, thread, project))
            self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?,?,?,'codex')",
                            (thread,json.dumps({"nativeThreadRef":{"nativeId":thread+"-session","strength":"strong"}}),thread))
        self.db.commit()
        (self.home / "userdata/settings.json").write_text(json.dumps({
            "providerInstances":{"codex":{"driver":"codex"}, "other":{"driver":"codex"}}}))
        passage = dict(self.config["seats"]["a"][0],scope="Private advice")
        profile = {"excludedProjects":["excluded"],
                   "projectAdvisors":{"scratchProject":"scratch","passages":[passage]}}
        self.config["architectProfile"] = profile
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        for lead in ("design","second","new"):
            event = {"session_id":lead+"-session","hook_event_name":"UserPromptSubmit"}
            self.assertIn("Private advice",support.hook_context(self.home, lead, event))
            self.assertFalse(support.hook_context(self.home, lead, event))
            self.assertNotIn("Private advice",support.render(self.home,lead))
        self.doc.write_text("start\nContinue the commissioned design after a candidate fails.\nend")
        event = {"session_id":"design-session","hook_event_name":"UserPromptSubmit"}
        self.assertIn("commissioned design",support.hook_context(self.home,"design",event))
        for source in ("compact","resume"):
            self.assertIn("commissioned design",support.hook_context(self.home,"design",
                {**event,"hook_event_name":"SessionStart","source":source}))
        for thread in ("child","scratch","held"):
            self.assertEqual([],support.architect_passages(self.home,self.db,thread,None,profile))
        self.assertNotIn("child",support.goal_observers(self.home,self.config))
        self.assertIn("design",support.goal_observers(self.home,self.config))
        self.db.execute("UPDATE orchestration_v2_projection_threads SET provider_instance_id='other' WHERE thread_id='design'")
        self.assertEqual([],support.architect_passages(self.home,self.db,"design",None,profile))
        self.db.execute("""UPDATE orchestration_v2_projection_provider_threads SET provider_instance_id='other',
                    payload_json=json_set(payload_json,'$.nativeThreadRef.nativeId','next') WHERE thread_id='design'""")
        self.assertEqual([],support.architect_passages(self.home,self.db,"design","design-session",profile))
        self.assertEqual([passage],support.architect_passages(self.home,self.db,"design","next",profile))

    def test_pi_advisor_follows_only_the_current_workflows_primary(self):
        spec = importlib.util.spec_from_file_location("astra", path.with_name("astra_reply.py"))
        astra = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(astra)
        project = "f222c9ae-9138-4e9e-aed8-ac655b6ee144"
        native = "/private/active.jsonl"
        model = dict(instanceId="piWorkflows", model="openai-codex/gpt-6.3-astra")
        ref = dict(driver="pi", nativeId=native, strength="strong")
        instance = dict(driver="pi", enabled=True,
                        config={"binaryPath":str(Path.home() / "projects/qq-workflows/tools/pi/pi-architect")},
                        environment=[dict(name="QQ_PI_PROJECT_ID",value=project),
                                     dict(name="QQ_PI_WORKSPACE",value="1")])
        profile = {"projectAdvisors":{"scratchProject":"scratch","passages":[self.config["seats"]["a"][0]]}}
        self.config["architectProfile"] = profile
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        (self.home / "userdata/settings.json").write_text(json.dumps({
            "providerInstances":{"piWorkflows":instance,"other":instance}}))
        self.db.executescript("""
            ALTER TABLE orchestration_v2_projection_threads ADD COLUMN runtime_mode;
            CREATE TABLE orchestration_v2_projection_runs(thread_id,run_id,ordinal,status);
            INSERT INTO orchestration_v2_projection_runs VALUES('lead','run',1,'running');
        """)
        def bound(pid=project, name="piWorkflows", access="full-access", active=ref, **extra):
            self.db.execute("DELETE FROM orchestration_v2_projection_threads WHERE thread_id='lead'")
            self.db.execute("DELETE FROM orchestration_v2_projection_provider_threads WHERE thread_id='lead'")
            self.db.execute("""INSERT INTO orchestration_v2_projection_threads
                VALUES ('lead',NULL,?,'p',NULL,?,?,?)""",
                (json.dumps({"modelSelection":model,**extra}), name, pid, access))
            self.db.execute("""INSERT INTO orchestration_v2_projection_provider_threads
                VALUES ('lead',?,'p',?)""", (json.dumps({"nativeThreadRef":active,"goal":None}),name))
            self.db.commit()
            return astra.CaseReporter.for_parent(self.home,"lead")
        self.assertIsNone(bound(pid="other"))
        self.assertIsNone(bound(name="other"))
        self.assertIsNone(bound(access="approval-required"))
        self.assertIsNone(bound(modelSelection=dict(model,model="default")))
        self.assertIsNone(bound(lineage={"relationshipToParent":"subagent"}))
        self.assertIsNone(bound(delegatedFrom={"threadId":"any"}))
        self.assertIsNone(bound(active=dict(ref,strength="weak")))
        self.assertTrue(bound().advice_only)
        turn = {"thread":{"latestRunId":"run","activeRunId":"run"}}
        with patch.dict(os.environ, QQ_PI_SESSION_FILE=native):
            astra.verify_pi_turn(self.home,"lead",turn)
            bound(active=dict(ref,nativeId="/private/new.jsonl"))
            with self.assertRaisesRegex(RuntimeError,"superseded"):
                astra.verify_pi_turn(self.home,"lead",turn)
            bound()
            self.db.execute("UPDATE orchestration_v2_projection_runs SET run_id='new',ordinal=2")
            self.db.commit()
            with self.assertRaisesRegex(RuntimeError,"superseded"):
                astra.verify_pi_turn(self.home,"lead",turn)

    def test_private_advice_follows_only_registered_codex_leads(self):
        self.db.executescript("""
            INSERT INTO orchestration_v2_projection_threads
              VALUES ('a',NULL,'{}','lead',NULL,'codex','art');
            INSERT INTO orchestration_v2_projection_provider_threads
              VALUES ('a','{"nativeThreadRef":{"nativeId":"lead-session","strength":"strong"}}','lead','codex');
            UPDATE orchestration_v2_projection_provider_threads SET provider_instance_id='codex';
            UPDATE orchestration_v2_projection_threads SET provider_instance_id='codex',project_id='art',
              payload_json=json_set(payload_json,'$.modelSelection.model','gpt-6.3-astra');
        """)
        self.db.commit()
        (self.home / "userdata/settings.json").write_text(json.dumps({
            "providerInstances":{"codex":{"driver":"codex"}}}))
        article = self.config["seats"]["a"][0]
        advice = {"threads":{"a":"art","child":"art","other":"different"},
                  "passages":[dict(article,scope="Advise privately")]}
        profile = {"codexAdvisors":advice,"path":str(self.doc),"passages":[dict(article,scope="Writer")]}
        self.config["architectProfile"] = profile
        registry = self.home / "workflow-support/registry.json"
        registry.write_text(json.dumps(self.config))
        writer = importlib.util.spec_from_file_location("writer", path.with_name("astra_reply.py"))
        module = importlib.util.module_from_spec(writer)
        writer.loader.exec_module(module)
        def recipient(name):
            return module.CaseReporter.for_parent(self.home, name)
        self.assertTrue(recipient("a").advice_only)
        self.assertEqual(recipient("a").draft_checks, [])
        article["draftCheck"] = True
        registry.write_text(json.dumps(self.config))
        self.assertEqual(recipient("a").draft_checks, ["start\ncurrent rule\nend"])
        # A decision from another conversation can be missing from the
        # advisor's history while the project already has it in its brief.
        private = self.home / "decision.md"
        private.write_text("Omit this\nOwner kept the original.\nOmit this too")
        self.config["seats"]["a"].append(dict(
            scope="Settled decision", path=str(private), start="Owner kept",
            end="the original.", draftCheck="advisorOnly"))
        registry.write_text(json.dumps(self.config))
        self.assertEqual(recipient("a").draft_checks,
                         ["start\ncurrent rule\nend", "Owner kept the original."])
        for text in (support.render(self.home, "a", inbox_summary=True),
                     support.render(self.home, "a", recipient="child"),
                     support.render(self.home, "child")):
            self.assertIn("current rule", text)
            self.assertNotIn("Owner kept", text)
        self.assertIsNone(recipient("child"))
        self.config["seats"]["a"].pop()
        article.pop("draftCheck")
        registry.write_text(json.dumps(self.config))
        self.assertIsNone(recipient("a").lead_title)
        self.assertEqual(recipient("a").goal, {"status":"unknown"})
        self.db.execute("""INSERT INTO orchestration_v2_projection_provider_threads
            VALUES ('a','{"goal":{"status":"active","objective":"Old work"}}','former','codex')""")
        def read_goal(value):
            self.db.execute("""UPDATE orchestration_v2_projection_provider_threads
                SET payload_json=json_set(payload_json,'$.goal',json(?)) WHERE provider_thread_id='lead'""",
                (json.dumps(value),))
            self.db.commit()
            return recipient("a").goal
        self.assertEqual(read_goal(None), {"status":"none"})
        self.assertEqual(read_goal({"status":"complete","objective":"Show a study"}), {"status":"complete"})
        self.assertEqual(read_goal({"status":"new_state"}), {"status":"unknown"})
        active = {"status":"active","objective":"Finish the jacket"}
        self.assertEqual(read_goal(dict(active, tokensUsed=100)), active)
        shortened = read_goal(dict(active, objective="begin " + "x"*2000 + " end"))["objective"]
        self.assertLessEqual(len(shortened), 1200)
        self.assertTrue(shortened.startswith("begin ") and shortened.endswith(" end"))
        # The outbox timer can notice a goal ending after the lead's last reply.
        reports = module.sibling("advisor_reports")
        def sample():
            self.assertEqual(reports.source_exchange(self.home, {
                "inbox":self.config["inbox"],"source":self.config["environmentId"],"ack":[]}), [])
        read_goal(active)
        sample()
        read_goal({"status":"complete"})
        sample()
        read_goal({"status":"active","objective":"Sleeve comparison"})
        lead = recipient("a")
        lead.observe()
        self.assertEqual([entry["goal"] for entry in lead.history], [active,{"status":"complete"}])
        self.db.execute("""UPDATE orchestration_v2_projection_threads
                              SET payload_json=json_set(payload_json,'$.title','[3SEN] models')
                            WHERE thread_id='a'""")
        self.db.commit()
        self.assertEqual(recipient("a").lead_title, "[3SEN] models")
        for thread in ("other", "child", "b", "qq"):
            self.assertIsNone(recipient(thread))
        event = {"session_id":"lead-session","hook_event_name":"UserPromptSubmit"}
        first = support.hook_context(self.home, "a", event)
        self.assertIn("Advise privately", first)
        self.assertNotIn("Writer", first)
        self.assertEqual("", support.hook_context(self.home, "a", event))
        self.assertEqual(first, support.hook_context(self.home, "a", {
            **event,"hook_event_name":"SessionStart","source":"compact"}))
        self.assertNotIn("Advise privately", support.render(self.home,"child",inbox_summary=True))
        self.assertEqual([],support.architect_passages(self.home,self.db,"a","former-session",profile))
        for column, value in (("project_id","different"), ("provider_instance_id","other"),
                              ("archived_at","now"), ("payload_json","{}")):
            self.db.execute(f"UPDATE orchestration_v2_projection_threads SET {column}=? WHERE thread_id='a'",(value,))
            self.assertEqual([], support.architect_passages(self.home,self.db,"a",None,profile))
            self.db.rollback()
        profile["excludedProjects"] = ["art"]
        registry.write_text(json.dumps(self.config))
        self.assertIsNone(recipient("a"))

    def commission(self):
        self.db.executescript("""
            ALTER TABLE orchestration_v2_projection_messages ADD COLUMN run_id;
            CREATE TABLE orchestration_v2_projection_subagents
                (thread_id,child_thread_id,subagent_id,origin,status,payload_json);
            CREATE TABLE orchestration_v2_projection_runs (thread_id,run_id,ordinal,status,payload_json);
            CREATE TABLE orchestration_v2_projection_turn_items (thread_id,run_id,ordinal,type,payload_json);
            UPDATE orchestration_v2_projection_threads
               SET payload_json=json_set(payload_json,'$.forkedFrom.nodeId','job') WHERE thread_id='child';
            INSERT INTO orchestration_v2_projection_runs VALUES ('child','run',1,'running','{}');
        """)
        method = self.home / "method"
        method.write_text("commissioned")
        packet = f"Applicable workflow: read {method} (SHA-256 {'0'*64}) before acting and follow it."
        self.db.execute("INSERT INTO orchestration_v2_projection_subagents VALUES ('a','child','job','app_owned','running',?)",
                        (json.dumps({"prompt": packet}),))
        self.db.commit()
        ledger = self.home / "astra-planner/threads" / hashlib.sha256(b"a").hexdigest() / "outcomes.json"
        ledger.parent.mkdir(parents=True)
        ledger.write_text(json.dumps({"thread": "a", "workflows": {"paths": [str(method)]}, "sends": {},
                                     "rows": {"drawing": {"handles": {"childThreadId": "child", "taskId": "job"}}}}))
        return ledger, method

    def test_compact_methods_retain_the_digest_and_do_not_repeat_the_worker_pin(self):
        _, method = self.commission()
        source = self.config["seats"]["a"][0]
        source.update(methods=[str(method)], compactMethods=True)
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "native"}
        for text in ("first revision", "restored after a correction"):
            method.write_text(text)
            brief = support.hook_context(self.home, None, event)
            self.assertIn(f"{hashlib.sha256(method.read_bytes()).hexdigest()}  {method}", brief)
            self.assertEqual(brief.count(str(method)), 1)

    def test_commissioned_files_restore_on_lifecycle_only(self):
        ledger, method = self.commission()
        before = ledger.read_bytes()
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "native"}
        expected = f"{method} (SHA-256 {hashlib.sha256(method.read_bytes()).hexdigest()})"
        self.assertIn(expected, support.hook_context(self.home, None, event))
        self.assertEqual("", support.hook_context(self.home, None, event))
        self.assertNotIn(str(method), support.render(self.home, "a", recipient="child"))
        self.assertNotIn(str(method), support.render(self.home, "other", inbox_summary=True))
        method.write_text("changed contents")
        changed = support.hook_context(self.home, None, event)
        self.assertIn(str(method), changed)
        self.assertNotIn(expected, changed)
        for kind in ("resume", "compact"):
            self.assertEqual(changed, support.hook_context(self.home, None,
                             {**event, "hook_event_name": "SessionStart", "source": kind}))
            self.assertEqual("", support.hook_context(self.home, None, event))
        self.db.execute("""UPDATE orchestration_v2_projection_provider_threads SET
                         payload_json=json_set(payload_json,'$.nativeThreadRef.nativeId','new-native')""")
        self.db.commit()
        self.assertEqual(changed, support.hook_context(self.home, None, {**event, "session_id": "new-native"}))
        self.assertNotIn(str(method), support.render(self.home, "child", "native", inbox_summary=True))
        method.unlink()
        self.assertIn("Workflow source unavailable", support.hook_context(self.home, None,
                      {**event, "session_id": "new-native"}))
        self.assertEqual(before, ledger.read_bytes())

    def test_workflow_rebind_requires_current_task_and_delivered_source(self):
        ledger, old = self.commission()
        state = json.loads(ledger.read_text())
        new = self.home / "different-method"
        new.write_text("new assignment method")
        state["workflows"]["paths"] = [str(new)]
        ledger.write_text(json.dumps(state))
        context = support.render(self.home, "child", inbox_summary=True)
        self.assertNotIn(str(old), context)
        self.assertNotIn(str(new), context)
        self.assertIn("no longer bound", context)
        packet = f"Correction\n\nApplicable workflow: {new} (SHA-256 {'a'*64})"
        state["sends"]["handoff"] = {"operation": "thread-send", "outcome": "drawing", "payload": {"message": packet},
                                     "receipt": {"threadId": "child", "messageId": "actual"}}
        ledger.write_text(json.dumps(state))
        self.assertNotIn(str(new), support.render(self.home, "child", inbox_summary=True))
        self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('child','actual','user',1,?,'run')",
                        (json.dumps({"senderThreadId": "a", "text": packet}),))
        self.db.commit()
        self.assertIn(str(new), support.render(self.home, "child", inbox_summary=True))
        self.db.execute("""INSERT INTO orchestration_v2_projection_runs VALUES
            ('child','different',2,'running','{"delegatedTaskId":"new-job"}')""")
        self.db.commit()
        self.assertNotIn(str(new), support.render(self.home, "child", inbox_summary=True))

    def test_attributed_direction_gets_its_independent_source_at_the_time_of_issue(self):
        self.commission()
        self.db.executescript("""
            ALTER TABLE orchestration_v2_projection_subagents ADD COLUMN run_id;
            ALTER TABLE orchestration_v2_projection_subagents ADD COLUMN started_at;
            ALTER TABLE orchestration_v2_projection_turn_items ADD COLUMN turn_item_id;
        """)

        def say(key, at, text, sender=False, run="parent", **kw):
            thread = "child" if sender else "a"
            data = dict(createdBy="agent", creationSource="mcp", senderThreadId="a") if sender else dict(
                createdBy="user", creationSource="mobile")
            data.update(kw)
            self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?,?,'user',?,?,?)",
                            (thread, key, at, json.dumps(dict(data, text=text)), "run" if sender else run))
            self.db.execute("""INSERT INTO orchestration_v2_projection_turn_items
                               VALUES (?,?,?,'user_message','{}',?)""", (thread, run, at, "turn-item:message:" + key))
            self.db.commit()

        def assign(note, role="design"):
            brief = f"Act as the {role} sub-agent for this task.\n\n{note}"
            self.db.execute("""UPDATE orchestration_v2_projection_subagents SET run_id='parent',
                               started_at=10, payload_json=?""", (json.dumps(dict(prompt=brief)),))
            self.db.execute("DELETE FROM orchestration_v2_projection_messages WHERE message_id='job'")
            say("job", 11, brief, True)

        quote = "In the drawing the waist seems wider, I think."
        say("feedback", 1, "Unrelated. " + quote + " Separate topic.")
        say("other", 2, "Old waist.", run="earlier")
        say("peer", 3, "Peer waist.", senderThreadId="someone")
        say("timer", 4, "Scheduled waist.", scheduledTaskId="timer")
        say("tool", 5, "Tool waist.", createdBy="agent")
        say("later", 12, "Keep the waist as is.", creationSource="web")
        direction = "The owner's target is a thick-waisted figure."
        assign(direction)
        event = dict(session_id="native", hook_event_name="UserPromptSubmit")
        hook = lambda: support.hook_context(self.home, None, event)
        self.assertNotIn(quote, hook())
        self.config["briefSourceTerms"] = {"a": ["waist", "sleeve"]}
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        first = hook()
        self.assertIn(quote, first)
        self.assertIn("rule out the lead’s proposed edit", first)
        self.assertNotIn("thick-waisted", first)
        self.assertEqual(1, first.count("waist"))
        self.assertNotIn("Unrelated", first)
        self.assertIn(quote, support.render(self.home, "a", recipient="child"))
        self.assertNotIn(quote, support.render(self.home, "a", inbox_summary=True))
        self.assertNotIn(quote, support.render(self.home, "child", "elsewhere", inbox_summary=True))
        self.assertEqual("", hook())
        say("production", 13, "The camera is ready.", True)
        self.assertEqual("", hook())
        say("correction", 14, "Owner clarification about the waist.", True)
        changed = hook()
        self.assertNotIn(quote, changed)
        self.assertIn("Keep the waist as is.", changed)
        for kind in ("resume", "compact"):
            self.assertEqual(changed, support.hook_context(self.home, None, dict(
                event, hook_event_name="SessionStart", source=kind)))
            self.assertEqual("", hook())
        self.db.execute("DELETE FROM orchestration_v2_projection_messages WHERE created_at>11")
        for role, note in [("review", direction), ("design", "Owner mentioned sleeves."),
                           ("design", "Fit the waist."), ("implementation", "Owner said " + quote)]:
            assign(note, role)
            self.assertNotIn("Owner feedback", support.render(self.home, "a", recipient="child"))
        assign(direction, "implementation")
        self.assertIn(quote, hook())
        self.db.execute("""INSERT INTO orchestration_v2_projection_runs VALUES
                           ('child','other',2,'running','{}')""")
        self.db.commit()
        self.assertNotIn(quote, support.render(self.home, "a", recipient="child"))

    def test_read_only_stock_steer_receipts(self):
        ledger, _ = self.commission()
        before = ledger.read_bytes()
        def message(key, intent, sender="a", caller="one"):
            mid = f"message:mcp:{caller}:thread-send:{key}"
            body = dict(senderThreadId=sender, createdBy="agent", creationSource="mcp", text="Correct the second step.")
            self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('child',?,'user',1,?,'run')",
                            (mid, json.dumps(body)))
            self.db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES ('child','run',1,'user_message',?)",
                            (json.dumps({"messageId": mid, "inputIntent": intent}),))
            self.db.commit()
            return mid
        mid = message("fix%20%25", "steer")
        message("restart", "turn_start")
        message("queue", "queued_turn")
        message("someone-else", "steer", sender="other")
        exact = self.cli("steers", "--thread", "a", "--recipient", "child", "--request", "fix %")
        self.assertEqual(exact.returncode, 0, exact.stderr)
        self.assertEqual(json.loads(exact.stdout), [dict(threadId="child", runId="run", messageId=mid,
                         delivery="steered", clientRequestId="fix %")])
        self.assertEqual(json.loads(exact.stdout), support.steer_receipts(self.db, "a", "child"))
        self.assertEqual([], support.steer_receipts(self.db, "other", "child"))
        self.assertEqual([], support.steer_receipts(self.db, "a", "other"))
        message("fix%20%25", "steer", caller="two")
        with self.assertRaisesRegex(ValueError, "multiple T3 messages"):
            support.steer_receipts(self.db, "a", "child", "fix %")
        self.assertEqual(before, ledger.read_bytes())
        self.assertEqual(["registry.json"], [p.name for p in (self.home / "workflow-support").iterdir()])

    def test_case_recovery(self):
        for i, txt in enumerate(("ordinary conversation","[workflow case] example")):
            self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('qq',?,'user',1,?)",
                            (str(i),json.dumps({"text":txt})))
        self.db.commit()
        self.assertEqual(support.inbox_rows(self.home,self.config,self.db),
                         [("1","[workflow case] example",None)])
        self.assertIn("1 open", support.render(self.home, "qq", inbox_summary=True))

    def add_case(self, key):
        self.db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('qq',?,'user',1,?)",
                        (key, json.dumps({"text": "[workflow case] " + key})))
        self.db.commit()

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(path), *args], input="Finding on the reported case",
                              env={**os.environ, "T3CODE_HOME": str(self.home), "T3CODE_THREAD_ID": "qq"},
                              text=True, capture_output=True)

    def test_queue_summary_keeps_older_work_visible_after_a_batch_close(self):
        self.add_case("old")
        self.add_case("batch")
        with support.dispositions(self.home) as journal:
            journal.execute("CREATE TABLE dispositions(id TEXT PRIMARY KEY, finding TEXT NOT NULL)")
            journal.execute("INSERT INTO dispositions VALUES ('batch','private verdict')")
            journal.execute("CREATE TABLE advisor_inbox(inbox, id, report, received)")
            journal.executemany("INSERT INTO advisor_inbox VALUES ('qq',?,?,?)",
                                [('batch', 'retry', 2), ('later', 'private details', 3)])
        self.assertEqual(support.queue_summary(self.home, "qq"),
                         dict(received=3, closed=1, open=2, oldest_received=1))
        with self.assertRaises(ValueError):
            support.queue_summary(self.home, "child")
        brief = support.render(self.home, "qq", inbox_summary=True)
        self.assertIn("2 open", brief)
        self.assertIn("cases --open", brief)
        self.assertNotIn("oldest alongside urgent", brief)
        self.assertNotIn("private details", brief)

    def test_adoption_checks_all_current_receipts_and_source(self):
        self.add_case("example")
        close = ["close", "--case", "example", "--outcome", "adopted"]
        trial = ["--trial", "original take", "worker caught the dropped frame"]
        hook = ["--hook", "child", str(self.doc), "current rule"]
        cache = self.home / "workflow-support/delivered.sqlite"
        missing = self.cli(*close, *trial, *hook)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("no current hook receipt for child", missing.stderr)
        self.assertIn("send it directly", missing.stderr)
        self.assertFalse(cache.exists())
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "native"}
        support.hook_context(self.home, None, event)
        for flags in [trial, hook, trial + hook[:-1] + ["unrelated method"],
                      trial + hook[:2] + [str(self.home / "other"), "current rule"],
                      trial + hook + ["--hook", "unregistered", str(self.doc), "current rule"]]:
            with self.subTest(flags=flags):
                self.assertNotEqual(self.cli(*close, *flags).returncode, 0)
        self.doc.write_text("start\ncurrent rule revised\nend")
        stale = self.cli(*close, *trial, *hook)
        self.assertEqual(stale.stderr, missing.stderr)
        self.assertIsNone(json.loads(self.cli("cases").stdout)[0]["disposition"])
        support.hook_context(self.home, None, event)
        result = self.cli(*close, *trial, *hook)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("send it directly", result.stderr)
        record = json.loads(self.cli("cases").stdout)[0]["disposition"]
        for field in ["Local hook verified: child", "session native", "SHA-256", "current rule",
                      str(self.doc), "original take", "worker caught the dropped frame"]:
            self.assertIn(field, record)

    def test_an_end_anchor_may_wrap_across_lines(self):
        self.doc.write_text("before\nstart of the rule\n  and are never how the owner is asked to\n  judge.\nafter")
        source = {"scope": "Review", "path": str(self.doc), "start": "start of the rule",
                  "end": "are never how the owner is asked to judge."}
        text = support.passage(source)
        self.assertTrue(text.endswith("  judge."))
        self.assertNotIn("after", text)
        with self.assertRaisesRegex(ValueError, "missing end anchor"):
            support.passage({**source, "end": "never judged"})

    def test_unavailable_sources_and_superseded_native_session(self):
        self.add_case("example")
        args = ["close", "--case", "example", "--outcome", "adopted", "--trial", "take", "caught",
                "--hook", "child", str(self.doc), "current rule"]
        event = {"hook_event_name": "SessionStart", "session_id": "native"}
        support.hook_context(self.home, None, event)
        self.db.execute("UPDATE orchestration_v2_projection_threads SET active_provider_thread_id='next'")
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('child',?,'next',NULL)",
                        (json.dumps({"nativeThreadRef": {"strength": "strong", "nativeId": "new"}}),))
        self.db.commit()
        self.assertIn("no current hook receipt", self.cli(*args).stderr)
        missing = {**self.config["seats"]["a"][0], "path": str(self.home / "missing.md")}
        self.config["seats"]["a"].append(missing)
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        self.assertIn("unavailable", support.hook_context(self.home, None, {**event, "session_id": "new"}))
        self.assertNotEqual(self.cli(*args).returncode, 0)
        self.assertIsNone(json.loads(self.cli("cases").stdout)[0]["disposition"])

    def test_adoption_through_architect_profile_only(self):
        self.add_case("profile")
        profile = self.home / "architect.md"
        self.config["architectProfile"] = {"path": str(profile), "passages": self.config["seats"]["a"]}
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        settings = {"providerInstances": {"architect": {"driver": "claudeAgent", "config": {
            "launchArgs": f'--append-system-prompt-file "{profile}"'}}}}
        (self.home / "userdata/settings.json").write_text(json.dumps(settings))
        self.db.execute("""INSERT INTO orchestration_v2_projection_threads
                           (thread_id,payload_json,active_provider_thread_id,provider_instance_id,project_id)
                           VALUES ('parent','{}','p','architect','project')""")
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('parent',?,'p','architect')",
                        (json.dumps({"nativeThreadRef": {"strength": "strong", "nativeId": "parent-session"}}),))
        self.db.commit()
        event = {"hook_event_name": "SessionStart", "session_id": "parent-session"}
        self.assertIn("current rule", support.hook_context(self.home, None, event))
        result = self.cli("close", "--case", "profile", "--outcome", "adopted", "--trial", "replay", "caught",
                          "--hook", "parent", str(self.doc), "current rule")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_workflow_seat_checks_preclosure_summary(self):
        self.add_case("inbox")
        self.db.execute("""INSERT INTO orchestration_v2_projection_threads(thread_id,payload_json,active_provider_thread_id)
                           VALUES ('qq','{}','inbox')""")
        self.db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('qq',?,'inbox',NULL)",
                        (json.dumps({"nativeThreadRef": {"strength": "strong", "nativeId": "local"}}),))
        self.db.commit()
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "local"}
        close = ["close", "--case", "inbox", "--outcome", "adopted", "--trial", "replay", "caught"]
        self.assertIn("1 open", support.hook_context(self.home, None, event))
        self.assertNotEqual(self.cli(*close, "--hook", "qq", str(self.doc), "1 open").returncode, 0)
        self.add_case("second")
        self.config["seats"]["qq"] = self.config["seats"]["a"]
        (self.home / "workflow-support/registry.json").write_text(json.dumps(self.config))
        self.assertIn("2 open", support.hook_context(self.home, None, event))
        hook = ["--hook", "qq", str(self.doc), "current rule"]
        second = ["close", "--case", "second", *close[3:]]
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = [pool.submit(self.cli, *args, *hook) for args in (close, second)]
            results = [run.result() for run in runs]
        self.assertEqual(sum(result.returncode == 0 for result in results), 1)
        failed = next(index for index, result in enumerate(results) if result.returncode)
        self.assertIn("no current hook receipt", results[failed].stderr)
        self.assertIn("1 open", support.hook_context(self.home, None, event))
        result = self.cli(*(close, second)[failed], *hook)
        self.assertEqual(result.returncode, 0, result.stderr)
        updated = support.hook_context(self.home, None, event)
        self.assertIn("current rule", updated)
        self.assertNotIn("1 open", updated)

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
