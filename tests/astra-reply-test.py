"""Owner provenance, memory across turns, and the two advisor entry points."""
import importlib.util
import hashlib
import io
import json
import runpy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

module_path = (Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect"
               / "scripts/astra_reply.py")
spec = importlib.util.spec_from_file_location("astra_reply", module_path)
astra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(astra)
invoke = astra.invoke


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

    def test_corrected_question_history_cannot_reuse_previous_advice(self):
        original = self.snap["messages"].copy()
        self.snap["messages"].append(dict(message(2, "Keep the power check."), via="T3 question response",
                                          preceding_assistant_text="Which drawing?"))
        self.review("choice", answer={"reply": "Old decision."})
        self.assertEqual(self.payload["owner_messages"][-1]["via"], "T3 question response")
        self.assertIn("question_responses", self.payload)
        self.assertIn("via", astra.excerpt(self.snap["messages"][-1], 10))
        self.snap["messages"] = original
        self.review("choice", answer={"reply": "Still open."})
        self.assertIsNone(self.invoke.call_args.args[2])
        self.assertNotIn("your_last_answer_before_this_session", self.payload)
        self.assertNotIn("question_responses", self.payload)
        self.assertEqual(self.payload["owner_messages"], [{"at": "00001", "text": "First request"}])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        mock = patch.object(astra, "invoke")
        self.invoke = mock.start()
        self.addCleanup(mock.stop)
        self.snap = {"thread": {"latestRunId": "first"}, "messages": [message(1, "First request")]}

    def review(self, draft="draft", *, consult=False, answer=None, snapshot=True):
        if answer is not None:
            self.invoke.return_value = ("session-1", json.dumps(answer), {"input_tokens": 10})
        return astra.review(self.folder, self.snap if snapshot else None, "Fable", draft, [],
                            consult=consult)

    @property
    def payload(self):
        return self.invoke.call_args.args[3]

    def test_temporary_state_denial_reuses_session_and_inbox_cannot_wake_itself(self):
        path = self.folder / "state.json"
        reporter = Mock(advice_only=True, local_only=False)
        with patch.object(astra.time, "sleep"), patch.object(
                Path, "read_text", side_effect=[PermissionError(), '{"session":"prior"}']):
            self.assertEqual(astra.read_state(path, reporter, self.snap, "draft"), {"session":"prior"})
        reporter.local_only = True
        with patch.object(Path, "read_text", side_effect=PermissionError), self.assertRaises(PermissionError):
            astra.read_state(path, reporter, self.snap, "draft")
        reporter.enqueue.assert_not_called()

    def test_missing_outbox_metadata_cannot_turn_a_denied_read_into_a_new_session(self):
        reporter = Mock(advice_only=True, local_only=False)
        reporter.enqueue.side_effect = FileNotFoundError("environment-id")
        with patch.object(astra.time, "sleep"), patch.object(Path, "read_text", side_effect=PermissionError):
            with self.assertRaisesRegex(FileNotFoundError, "environment-id"):
                astra.read_state(self.folder / "state.json", reporter, self.snap, "draft")
        self.assertFalse((self.folder / "state.denied").exists())

    def test_advice_only_is_separate_from_writing_and_can_report_privately(self):
        self.review(answer={"reply": "Old reply."})
        reporter = Mock(advice_only=True, draft_checks=[], decision_cards=[], history=[], thread="art", lead_title="[3SEN] visuals", goal=None)
        reporter.recent.return_value = []
        self.snap["thread"]["activeRunId"] = "current"
        self.invoke.return_value = ("separate", json.dumps({"reconsider": "The miss still folds early.",
            "workflow_case": {"topic":"peak", "finding":"The owner had to find the same fault twice."}}), {})
        result = astra.review(self.folder, self.snap, "Architect", "ready", [], reporter=reporter)
        self.assertEqual(self.payload["architect"], "[3SEN] visuals")
        self.assertEqual(self.invoke.call_args.kwargs["brief"], astra.ADVICE)
        self.assertIsNone(self.invoke.call_args.args[2])
        self.assertNotIn("your_last_answer_before_this_session", self.payload)
        self.assertIn("proceed", self.payload["response_format"])
        self.assertNotIn("reply", self.payload["response_format"])
        self.assertNotIn("workflow_case", result)
        reporter.enqueue.assert_called_once()
        self.assertEqual(reporter.enqueue.call_args.args[0]["run"], "current")
        self.invoke.return_value = ("separate", '{"proceed":"proceed"}', {})
        astra.review(self.folder, self.snap, "Visuals", "addressed", [], reporter=reporter)
        self.assertEqual(self.invoke.call_args.args[2], "separate")
        reporter.enqueue.assert_called_once()
        self.invoke.return_value = ("separate", '{"reply":"I will do it."}', {})
        with self.assertRaisesRegex(ValueError, "advisor result"):
            astra.review(self.folder, self.snap, "Visuals", "writer", [], reporter=reporter)

    def test_inbox_handles_its_own_finding_without_waking_itself(self):
        reporter = astra.CaseReporter(self.folder, "inbox", advice_only=True, local_only=True)
        case = {"topic":"lost outcome", "finding":"The work stopped at the first rejected option."}
        self.invoke.return_value = ("s",json.dumps({"reconsider":"Continue the trial.","workflow_case":case}),{})
        with patch.object(reporter, "enqueue") as send:
            result = astra.review(self.folder, self.snap, "Inbox", "ready", None, reporter=reporter)
            self.assertEqual(result["local_finding"], case)
            self.assertEqual(json.loads((self.folder/"state.json").read_text())["pending_findings"], [])
            send.assert_not_called()

    def test_decision_evidence_tracks_the_question_and_invalidates_only_the_answer_cache(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True)
        item = self.folder / "evidence"
        item.write_text("Second option wins")
        reporter.decision_cards = [dict(when=[["opening move"]], summary="Options", path=str(item),
                                        sha256=hashlib.sha256(item.read_bytes()).hexdigest())]
        self.invoke.return_value = ("advisor", json.dumps({"proceed":"proceed"}), {})
        def review(draft):
            astra.review(self.folder, self.snap, "Lead", draft, None, reporter=reporter)
        review("Ordinary question")
        self.assertNotIn("decision_evidence", self.payload)
        review("Opening move")
        self.assertIn("Second option wins", self.payload["decision_evidence"])
        self.snap["messages"].append(message(2, "What about the opening move?"))
        review("This has no other option.")
        self.assertIn("Second option wins", self.payload["decision_evidence"])
        review("This has no other option.")
        self.assertEqual(3, self.invoke.call_count)
        item.unlink()
        review("This has no other option.")
        self.assertEqual(4, self.invoke.call_count)
        self.assertEqual("advisor", self.invoke.call_args.args[2])
        self.assertIn("unavailable", self.payload["decision_evidence"])
        self.assertNotIn("Second option wins", self.payload["decision_evidence"])

    def test_local_catch_can_be_reported_with_proceed_after_private_advice(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True)
        self.snap["messages"] = [message(1, "Compare both sleeves with the original.")]
        advice = "The right sleeve is missing. Compare it before sending the pair."
        case = {"topic": "Right sleeve omitted from comparison",
                "finding": "The owner asked for both sleeves. The draft showed only the left. "
                           "The lead restored the right sleeve before delivery."}
        self.invoke.side_effect = [
            ("s", json.dumps({"reconsider": advice}), {}),
            ("s", json.dumps({"proceed": "proceed", "workflow_case": case}), {})]
        with patch.object(reporter, "enqueue") as send:
            first = astra.review(self.folder, self.snap, "Lead", "Left only.", None, reporter=reporter)
            self.assertEqual(first["reconsider"], advice)
            send.assert_not_called()
            result = astra.review(self.folder, self.snap, "Lead", "Both restored.", None, reporter=reporter)
            self.assertEqual(self.invoke.call_args.args[2], "s")
            self.assertEqual(set(result), {"proceed", "draft_path", "usage"})
            send.assert_called_once()
            packet = send.call_args.args[0]
            self.assertEqual({key: packet[key] for key in case}, case)
            self.assertNotIn(advice, json.dumps(packet))
            self.assertIn("Optional workflow_case", self.payload["response_format"])
            self.assertIn("incident evidence only", self.payload["response_format"])

    def test_claude_receives_advice_separately_from_wording(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True, needs_writer=True,
                                      goal={"status":"unknown"})
        case = {"topic":"lost goal", "finding":"The design paused at a rejected candidate."}
        self.invoke.side_effect = [
            ("advisor",json.dumps({"reconsider":"Test a replacement.","workflow_case":case}),{}),
            ("writer",'{"reply":"The candidate is withdrawn."}',{})]
        output = io.StringIO()
        with (patch.object(astra.CaseReporter,"for_parent",return_value=reporter),
              patch.dict(astra.os.environ,T3CODE_THREAD_ID="lead",T3CODE_HOME=str(self.folder)),
              patch.object(astra.sys,"argv",["astra_reply.py"]),
              patch.object(astra.sys,"stdin",io.TextIOWrapper(io.BytesIO(b"candidate withdrawn"))),
              patch.object(astra.sys,"stdout",output),
              patch.object(astra,"conversation",return_value=self.snap),
              patch.object(astra,"owner_notes",return_value=None),
              patch.object(astra,"seat_workers",return_value=(None,None)),
              patch.object(astra,"codex_command",return_value=["writer"]),
              patch.object(reporter,"enqueue") as send):
            astra.main()
        result = json.loads(output.getvalue())
        self.assertEqual(result["private_advice"], {"reconsider":"Test a replacement."})
        self.assertEqual(result["reply"], "The candidate is withdrawn.")
        self.assertEqual([c.kwargs["brief"] for c in self.invoke.call_args_list],[astra.ADVICE,astra.BRIEF])
        self.assertNotEqual(*[c.args[1] for c in self.invoke.call_args_list])
        self.assertEqual(self.payload["mode"], "wording only")
        self.assertEqual(self.payload["response_format"], "Return one JSON string field: reply")
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0]["advisor"],"Fable")

    def test_advice_attribution_precedes_cache_lookup(self):
        reporter = Mock(advice_only=True, draft_checks=[], decision_cards=[], history=[], thread="art", lead_title=None, goal=None)
        reporter.recent.return_value = []
        self.invoke.return_value = ("session", '{"proceed":"proceed"}', {})
        def advise():
            astra.review(self.folder, self.snap, "Architect", "next rounds", [], reporter=reporter)
        advise()
        self.assertEqual(self.payload["architect"], "Architect")
        reporter.lead_title = "[3SEN] models"
        advise()
        self.assertEqual(self.payload["architect"], "[3SEN] models")
        self.assertEqual(self.invoke.call_args.args[2], "session")
        advise()
        self.assertEqual(self.invoke.call_count, 2)

    def test_fable_route_is_tool_free_and_confirms_returned_model(self):
        def answer(args, **options):
            self.assertTrue(args[0].endswith(("claude-router","claude-router.exe")))
            for flag, value in (("--model","claude-fable-5-2"), ("--effort","high"), ("--tools","")):
                self.assertEqual(args[args.index(flag)+1], value)
            self.assertIn("--strict-mcp-config", args)
            self.assertEqual(options["env"]["CLAUDE_ROUTER_ADVISOR"], "off")
            sid = args[args.index("--resume" if "--resume" in args else "--session-id")+1]
            return Mock(returncode=0, stdout=json.dumps({"session_id":sid,"subtype":"success",
                        "modelUsage":{model:{}},"result":'{"proceed":"proceed"}'}).encode())
        model = "claude-fable-5-2"
        with patch.object(astra.subprocess, "run", side_effect=answer) as run:
            sid, _, _ = invoke(None, self.folder, None, {}, brief=astra.ADVICE)
            self.assertEqual(invoke(None, self.folder, sid, {}, brief=astra.ADVICE)[0], sid)
            self.assertIn("--resume",run.call_args.args[0])
            model = "wrong-model"
            with self.assertRaisesRegex(RuntimeError,"Expected Fable"):
                invoke(None, self.folder, sid, {}, brief=astra.ADVICE)

    def test_refusal_needs_confirmed_exhaustion_including_overflow(self):
        full = dict(authType="oauth",state="ok",available=True,fable={"full":True})
        spare = dict(authType="apiKey",state="ok",available=True,allowFable=True)
        self.assertFalse(astra.exhausted([]))
        self.assertFalse(astra.exhausted([full, spare]))
        self.assertFalse(astra.exhausted([dict(full, fable={"full":False})]))
        self.assertFalse(astra.exhausted([dict(full,state="dead")]))
        self.assertTrue(astra.exhausted([full, dict(spare,allowFable=False)]))
        self.assertTrue(astra.exhausted([full, dict(spare,state="capped",available=False)]))
        cooling = dict(spare,state="cooldown",available=False)
        self.assertFalse(astra.exhausted([full,cooling]))
        self.assertTrue(astra.exhausted([full,dict(cooling,credit={"exhausted":True})]))
        with patch.object(astra.http.client,"HTTPConnection") as network:
            response = network.return_value.getresponse.return_value
            response.status = 200
            astra.check_refusal("authentication failed")
            network.assert_not_called()
            response.read.return_value = json.dumps({"accounts":[full,spare]})
            astra.check_refusal("429")
            response.read.return_value = json.dumps({"accounts":[full]})
            with self.assertRaises(astra.FableExhausted):
                astra.check_refusal("no Claude Router account is available")
            network.return_value.request.side_effect = OSError("offline")
            astra.check_refusal("429")

    def test_astra_fallback_rebuilds_owner_history_and_returns_to_fable(self):
        history = [{"observed":"earlier","goal":{"status":"complete"}}]
        r = Mock(advice_only=True, draft_checks=[], decision_cards=[], history=history, thread="art", lead_title="Art",
                 goal={"status":"active","objective":"fit"}, home=self.folder)
        r.recent.return_value = []
        ok = ("fable-session", '{"proceed":"proceed"}', {})
        self.invoke.side_effect = [ok, astra.FableExhausted(), ("astra-session",'{"proceed":"proceed"}',{}),
                                   ok, RuntimeError("failed connection")]
        with patch.object(astra,"codex_command",return_value=["codex"]) as command:
            for draft in ("first", "fallback", "next"):
                astra.review(self.folder,self.snap,"Art",draft,None,reporter=r)
                self.assertEqual(self.payload["owner_messages"][0]["text"], "First request")
                self.assertEqual(self.payload["prior_goal_observations"],history)
                self.assertIsNone(self.invoke.call_args.args[2])
                self.assertEqual(self.invoke.call_args.kwargs["fallback"],draft=="fallback")
            with self.assertRaisesRegex(RuntimeError,"failed connection"):
                astra.review(self.folder,self.snap,"Art","broken",None,reporter=r)
            command.assert_called_once_with(self.folder,allow_override=False)

    def test_same_handoff_reconsidered_when_continuation_changes(self):
        self.review(answer={"reply":"Progress"})
        self.assertNotIn("lead_goal_at_last_sync", self.payload)
        reporter = Mock(advice_only=True, draft_checks=[], decision_cards=[], history=[], thread="art", lead_title="Art")
        reporter.recent.return_value = []
        self.invoke.return_value = ("session", '{"proceed":"proceed"}', {})
        for goal in ({"status":"complete"}, {"status":"active","objective":"Fit the sleeve"},
                     {"status":"active","objective":"Fit the whole jacket"}):
            reporter.goal = goal
            calls = self.invoke.call_count
            for _ in range(2):
                astra.review(self.folder, self.snap, "Art", "Keep the sleeve", [], reporter=reporter)
            self.assertEqual(self.invoke.call_count, calls + 1)
            self.assertEqual(self.payload["lead_goal_at_last_sync"], goal)

    def test_standing_check_tracks_drafts_and_retires_stale_advice(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True)
        reporter.recent = lambda: []
        def ask(draft="update", **kwargs):
            outcome = "ready" if kwargs.get("finish") else "proceed"
            self.invoke.return_value = ("session", json.dumps({outcome: "ok"}), {})
            astra.review(self.folder, self.snap, "Lead", draft, None, reporter=reporter, **kwargs)

        field = "standing_checks_for_this_draft"
        ask()
        self.assertNotIn(field, self.payload)
        reporter.draft_checks = ["Show the original."]
        ask()
        self.assertEqual(self.payload[field], reporter.draft_checks)
        self.assertIsNone(self.invoke.call_args.args[2])
        ask()
        self.assertEqual(self.invoke.call_count, 2)
        ask("second update")
        self.assertEqual(self.invoke.call_args.args[2], "session")
        self.assertEqual(self.payload[field], reporter.draft_checks)
        ask(finish=True)
        self.assertEqual(self.payload[field], reporter.draft_checks)
        reporter.draft_checks = ["Show the revision."]
        ask(finish=True)
        self.assertEqual(self.payload[field], reporter.draft_checks)
        self.assertIsNone(self.invoke.call_args.args[2])
        self.assertNotIn("your_last_answer_before_this_session", self.payload)
        reporter.draft_checks = []
        ask(finish=True)
        self.assertNotIn(field, self.payload)
        self.assertIsNone(self.invoke.call_args.args[2])

    def test_update_does_not_clear_completion_of_the_same_goal(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True,
                                       goal={"status":"active", "objective":"Resolve the whole fit."})
        self.snap["messages"] = [message(1, "Repair the fit, including the collar and both sleeves.")]
        def send(finish):
            return astra.review(self.folder, self.snap, "Lead", "Sleeve study verified.",
                                None, reporter=reporter, finish=finish)
        self.invoke.return_value = ("session", '{"proceed":"proceed"}', {})
        self.assertIn("proceed", send(False))
        self.assertNotIn("decision", self.payload)
        self.invoke.return_value = ("session", '{"reconsider":"The collar remains open."}', {})
        result = send(True)
        self.assertIn("reconsider", result)
        self.assertEqual(self.payload["mode"], "proposed completion")
        self.assertEqual(self.payload["owner_messages"], [])
        self.assertEqual(self.payload["latest_owner_message_again"]["text"], self.snap["messages"][0]["text"])
        self.assertEqual(self.payload["lead_goal_at_last_sync"], reporter.goal)
        self.assertNotIn("proceed", self.payload["response_format"])
        self.assertEqual(send(True), result)
        self.assertEqual(self.invoke.call_count, 2)
        self.snap["messages"].append(message(2, "Just the sleeve study today."))
        self.invoke.return_value = ("session", '{"ready":"The requested study is verified."}', {})
        self.assertIn("ready", send(True))
        self.assertNotIn("latest_owner_message_again", self.payload)
        self.assertEqual(self.invoke.call_count, 3)

    def test_finish_recovers_earlier_parts_displaced_by_one_busy_part(self):
        home = self.folder / "home"
        folder = home / "workflow-support/owner-notes"
        folder.mkdir(parents=True)

        def note(i, part, state="open", thread="lead"):
            return {"id": i, "part": part, "thread": thread, "state": state,
                    "at": f"2026-12-08T10:{i:02}:00.000Z", "text": "Earlier context. " * 25,
                    "about": {"text": "Previous fitting", "named": False}}

        guard = [dict(note(1, "hands"), text="The palm faces inward."),
                 dict(note(2, "feet"), text="Previous notes. " * 23 + "Compare the toes.",
                      point="Compare the toes."),
                 note(3, "stance", "accepted"), note(4, "head", "replaced"),
                 note(5, "eyes", thread="elsewhere")]
        coat = [note(6, "hands")] + [note(i, "sleeve") for i in range(7, 40)]
        for subject, notes in (("guard", guard), ("coat", coat)):
            (folder / (subject + ".json")).write_text(json.dumps({"subject": subject, "notes": notes}))
        update = astra.owner_notes(home, "lead")
        self.assertEqual({n["part"] for n in update["notes"]}, {"sleeve"})
        finish = astra.owner_notes(home, "lead", finish=True)
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True,
                                      goal={"status":"active", "objective":"Preserve guard and feet."})
        self.snap["messages"] = [message(1, "Check the whole fit."), message(2, "The sleeve pinches.")]
        self.invoke.return_value = ("session", '{"reconsider":"Check the hand and toes."}', {})
        astra.review(self.folder, self.snap, "Art", "Sleeve fixed. Pose unchanged.",
                     None, reporter=reporter, notes=finish, finish=True)
        sent = self.payload["open_owner_notes"]
        self.assertEqual([(n["subject"], n["id"]) for n in sent[:5]],
                         [("coat", 39), ("coat", 6), ("guard", 2), ("guard", 1), ("coat", 38)])
        self.assertEqual(sent[2]["text"], "Compare the toes.")
        self.assertIn("Previous fitting", sent[2]["said_of"])
        self.assertEqual(len(sent) + self.payload["open_owner_notes_left_out"], 36)
        self.assertLessEqual(len(json.dumps(sent, ensure_ascii=False)), 6000)
        self.assertIn("earlier concerns still in scope", self.payload["decision"])
        self.assertIn("Later decisions take precedence", self.payload["decision"])

    def test_revised_finish_question_reopens_cached_visual_clearance(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True)
        self.snap["messages"] = [message(1, "Keep the original stance and improve the coat.")]
        def finish():
            return astra.review(self.folder, self.snap, "Art",
                                "Reviewed A. Sending B with a better sleeve angle.",
                                None, reporter=reporter, finish=True)
        self.invoke.return_value = ("session", '{"ready":"The angle improved."}', {})
        with patch.object(astra, "FINISH_DECISION", "Is the study done?"):
            self.assertIn("ready", finish())
        self.invoke.return_value = ("session", '{"reconsider":"Compare B with the original stance."}', {})
        self.assertIn("reconsider", finish())
        self.assertIn("which version was reviewed", self.payload["decision"])
        self.assertIn("earlier strengths at risk", self.payload["decision"])
        self.assertIn("reconsider", finish())
        self.assertEqual(self.invoke.call_count, 2)

    def test_receiver_finish_rechecks_the_queue_even_when_the_draft_is_unchanged(self):
        lead = astra.CaseReporter(self.folder, "inbox", advice_only=True, local_only=True)
        other = astra.CaseReporter(self.folder, "lead", advice_only=True)
        support = astra.sibling("workflow_support")
        sibling = astra.sibling
        empty = dict(received=4, closed=4, open=0, oldest_received=None)
        pending = dict(received=6, closed=4, open=2, oldest_received="2026-12-05T05:00:00Z")

        def review(reporter, finish=True):
            return astra.review(self.folder, self.snap, "Lead", "Finished the batch.", None,
                                reporter=reporter, finish=finish)

        with (patch.object(astra, "sibling", lambda n: support if n == "workflow_support" else sibling(n)),
              patch.object(support, "queue_summary", return_value=empty) as summary):
            self.invoke.return_value = ("session", '{"proceed":"proceed"}', {})
            review(lead, False)
            self.assertNotIn("workflow_queue", self.payload)
            self.invoke.return_value = ("session", '{"ready":"The requested work is done."}', {})
            review(other)
            self.assertNotIn("workflow_queue", self.payload)
            summary.assert_not_called()
            self.assertIn("ready", review(lead))
            self.assertEqual(self.payload["workflow_queue"], empty)
            summary.return_value = pending
            self.invoke.return_value = ("session", '{"reconsider":"Oldest report is still runnable."}', {})
            self.assertIn("reconsider", review(lead))
            self.assertEqual(self.payload["workflow_queue"], pending)
            self.assertIn("batch boundary", self.payload["decision"])
            self.assertIn("reconsider", review(lead))
            self.assertEqual(self.invoke.call_count, 4)

    def test_finish_distinguishes_a_render_from_an_observation_of_that_render(self):
        reporter = astra.CaseReporter(self.folder, "lead", advice_only=True)
        self.snap["messages"] = [message(1, "Make the new symbol read clearly on the phone.")]
        def send(draft, finish):
            return astra.review(self.folder, self.snap, "Design", draft, None,
                                reporter=reporter, finish=finish)

        proof = "Same build rendered at three widths. Tap and animation checks pass."
        self.invoke.return_value = ("session", '{"proceed":"proceed"}', {})
        self.assertIn("proceed", send(proof, False))
        self.assertNotIn("decision", self.payload)
        self.invoke.return_value = ("session", '{"reconsider":"How does it read on the whole piece?"}', {})
        self.assertIn("reconsider", send(proof, True))
        self.assertIn("whole outgoing result at viewing size", self.payload["decision"])
        self.assertIn("If it is missing, use reconsider", self.payload["decision"])
        self.assertEqual(self.payload["latest_owner_message_again"]["text"], self.snap["messages"][0]["text"])

        seen = proof + " At pocket size the outline stays open and matches the other symbols."
        self.invoke.return_value = ("session", '{"ready":"The gap stays visible at pocket size."}', {})
        self.assertIn("ready", send(seen, True))
        self.assertEqual(self.payload["draft"], seen)
        self.assertEqual(self.invoke.call_count, 3)

    def test_completion_cannot_be_a_generic_proceed_or_writer_approval(self):
        r = astra.CaseReporter(self.folder, "lead", advice_only=True, goal={"status":"unknown"})
        self.invoke.return_value = ("session", '{"proceed":"proceed"}', {})
        with self.assertRaisesRegex(ValueError, "advisor result"):
            astra.review(self.folder, self.snap, "Lead", "Done", None, reporter=r, finish=True)
        with self.assertRaisesRegex(ValueError, "project architect"):
            astra.review(self.folder, self.snap, "Writer", "Done", [], finish=True)
        self.assertEqual(self.invoke.call_count, 1)

    def consult_lead(self, verdict, *flags):
        r = astra.CaseReporter(self.folder, "lead", advice_only=True,
                               goal={"status":"active", "objective":"Resolve the whole standing fit."})
        self.invoke.return_value = ("session", json.dumps(verdict), {})
        output = io.StringIO()
        with (patch.object(astra.CaseReporter, "for_parent", return_value=r),
              patch.dict(astra.os.environ, T3CODE_THREAD_ID="lead", T3CODE_HOME=str(self.folder)),
              patch.object(astra.sys, "argv", ["astra_reply.py", "--advise", *flags]),
              patch.object(astra.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"Both views supplied."))),
              patch.object(astra.sys, "stdout", output),
              patch.object(astra, "conversation", return_value=self.snap),
              patch.object(astra, "owner_notes", return_value=None)):
            astra.main()
        return json.loads(output.getvalue())

    def test_finish_flag_reuses_the_single_private_consultation(self):
        verdict = {"ready":"The owner commissioned only the matched views and both are supplied."}
        self.assertEqual(self.consult_lead(verdict, "--finish"), verdict)
        self.assertEqual(self.payload["mode"], "proposed completion")
        self.invoke.assert_called_once()

    def test_challenged_finish_returns_the_actual_goal_even_on_replay(self):
        verdict = {"reconsider":"The reader saw the earlier sleeve. The new cuff still pulls."}
        result = self.consult_lead(verdict, "--finish")
        self.assertEqual(result["reconsider"], verdict["reconsider"])
        self.assertEqual(result["lead_decision"]["objective"], "Resolve the whole standing fit.")
        self.assertIn("outgoing result", result["lead_decision"]["before_stopping"])
        self.assertEqual(self.consult_lead(verdict, "--finish"), result)
        self.invoke.assert_called_once()
        self.assertNotIn("lead_decision", self.payload)

    def test_progress_advice_has_no_completion_instruction(self):
        verdict = {"reconsider":"Compare both sleeves."}
        self.assertEqual(self.consult_lead(verdict), verdict)

    def test_decision_cannot_revive_a_cleared_goal_or_override_a_question(self):
        goal = {"status":"none", "objective":"An obsolete request."}
        check = astra.finish_response({"check":"Which version was shown?"}, goal)
        self.assertNotIn("objective", check["lead_decision"])
        question = {"ask_owner":"Which of these different directions?"}
        self.assertEqual(astra.finish_response(question, goal), question)

    def test_private_case_survives_interrupted_handoff(self):
        reporter = Mock()
        reporter.thread = "example-parent"
        reporter.recent.return_value = []
        reporter.enqueue.side_effect = OSError("spool temporarily unavailable")
        result = {"reply": "The corrected preview is ready.", "workflow_case": {
            "topic": "stale-preview", "finding": "Three previews used the previous garment."}}
        self.invoke.return_value = ("session", json.dumps(result), {})
        home = self.folder
        folder = home / "astra-replies" / astra.digest(reporter.thread)
        self.snap["thread"]["activeRunId"] = "current"
        returned = astra.review(folder, self.snap, "Fable", "preview", [], reporter=reporter)
        self.assertEqual(set(returned), {"reply", "usage", "draft_path"})
        self.assertEqual(reporter.enqueue.call_args.args[0]["run"], "current")
        self.assertTrue((folder / "state.json").is_file())
        reporter.enqueue.side_effect = None
        with patch.object(astra, "CaseReporter", return_value=reporter):
            astra.recover_findings(home)
            astra.recover_findings(home)
        self.assertEqual(reporter.enqueue.call_count, 2)
        self.assertEqual(astra.review(folder, self.snap, "Fable", "preview", [], reporter=reporter), returned)
        self.assertEqual(self.invoke.call_count, 1)
        self.assertEqual(reporter.enqueue.call_count, 2)

    def test_long_case_is_queued_not_dropped(self):
        reporter = Mock()
        reporter.thread = "example-parent"
        reporter.recent.return_value = []
        finding = "The board called a reversed owner decision deliberate. " * 36
        self.invoke.return_value = ("session", json.dumps({"reply": "Sent.", "workflow_case": {
            "topic": "board-departure", "finding": finding}}), {})
        astra.review(self.folder, self.snap, "Opus", "draft", [], reporter=reporter)
        self.assertGreater(len(finding), 1600)
        self.assertEqual(reporter.enqueue.call_args.args[0]["finding"], finding)

    def test_optional_case_cannot_change_primary_answer(self):
        reporter = Mock()
        reporter.thread = "example-parent"
        reporter.recent.return_value = []
        self.invoke.return_value = ("session", json.dumps({"proceed": "Continue the repair.",
                                   "workflow_case": {"destination": "somewhere else"}}), {})
        out = astra.review(self.folder, self.snap, "Opus", "draft", [], consult=True, reporter=reporter)
        self.assertIn("proceed", out)
        self.assertNotIn("workflow_case", out)
        reporter.enqueue.assert_not_called()

    def test_short_history_is_sent_whole(self):
        self.snap["messages"].extend([message(2, "Keep the cuffs still."), message(3, "Send the film.")])
        self.review(answer={"reply": "Sent."})
        self.assertEqual([m["at"] for m in self.payload["owner_messages"]], ["00001", "00002", "00003"])
        self.assertEqual(self.payload["earlier_owner_excerpts"], [])
        self.assertEqual(self.payload["owner_history"], {
            "complete_from": "00001", "earlier_messages": 0, "earlier_excerpts_given": 0})

    def test_old_decision_and_incremental_replay(self):
        rows = self.snap["messages"]
        rows.append(message(2, "other text " * 220 + "Never simulate the jacket in idle." + " filler" * 400))
        rows.append(message(3, "Keep the cuffs still in every take."))
        filler = "continue other work " * 60
        rows.extend(message(n, filler) for n in range(4, 145))
        self.review("jacket idle simulation", consult=True, answer={"reconsider": "Owner ruled on idle."})
        first = self.payload
        self.assertIn("Never simulate the jacket in idle.", str(first["earlier_owner_excerpts"]))
        # The budget holds the latest 100 of the 1200-character messages, so
        # the window starts at the 45th message and 44 precede it.
        self.assertEqual(len(first["owner_messages"]), astra.OWNER_WINDOW_CHARS // len(filler))
        self.assertEqual(first["owner_messages"][0]["at"], "00045")
        coverage = first["owner_history"]
        self.assertEqual(coverage["complete_from"], "00045")
        self.assertEqual(coverage["earlier_messages"], 44)
        sent = {m["at"] for m in first["earlier_owner_excerpts"] if m["at"] < "00045"}
        self.assertEqual(coverage["earlier_excerpts_given"], len(sent))
        self.assertGreaterEqual(len(sent), 1)
        self.assertNotIn("workflow", first)
        self.assertNotIn("scope", first)

        rows.append(message(145, "Return the saved clip."))
        answer = self.review("cuffs take clip", answer={"reply": "The clip"})
        self.assertEqual(self.invoke.call_args.args[2], "session-1")
        self.assertEqual(self.payload["owner_messages"], [{"at": "00145", "text": "Return the saved clip."}])
        later = self.payload["earlier_owner_excerpts"]
        self.assertIn("Keep the cuffs still", str(later))
        self.assertNotIn("Never simulate", str(later))
        # The session already holds the window; recall reaches only before it.
        self.assertTrue(all(m["at"] < "00045" for m in later))
        sent |= {m["at"] for m in later if m["at"] < "00045"}
        self.assertEqual(self.payload["owner_history"], {
            "complete_from": "00045", "earlier_messages": 44, "earlier_excerpts_given": len(sent)})
        self.assertGreater(len(sent), len([m for m in later if m["at"] < "00045"]))
        self.assertEqual(Path(answer["draft_path"]).read_text(), "cuffs take clip")
        self.assertEqual(self.review("cuffs take clip"), answer)
        self.assertEqual(self.invoke.call_count, 2)

        # A changed brief starts a new session with the window recomputed.
        rows.extend(message(n, filler) for n in range(146, 176))
        brief = self.folder / "brief.md"
        brief.write_text(astra.BRIEF.read_text(encoding="utf-8") + "\nChanged.", encoding="utf-8")
        with patch.object(astra, "BRIEF", brief):
            self.review("cuffs take clip")
        self.assertIsNone(self.invoke.call_args.args[2])
        fresh = self.payload
        start = fresh["owner_messages"][0]["at"]
        self.assertGreater(start, "00045")
        self.assertEqual(fresh["owner_history"], {
            "complete_from": start, "earlier_messages": sum(m["at"] < start for m in rows),
            "earlier_excerpts_given": len([m for m in fresh["earlier_owner_excerpts"] if m["at"] < start])})

        # So does a rewritten history.
        rows.pop(0)
        self.review("cuffs take clip")
        self.assertIsNone(self.invoke.call_args.args[2])
        start = self.payload["owner_messages"][0]["at"]
        self.assertEqual(self.payload["owner_history"]["complete_from"], start)
        self.assertEqual(self.payload["owner_history"]["earlier_messages"], sum(m["at"] < start for m in rows))

    def test_a_resumed_packet_cut_short_moves_the_complete_point(self):
        rows = self.snap["messages"]
        rows[:] = [message(n, "x" * 300) for n in range(1, 6)]
        with patch.object(astra, "OWNER_WINDOW_CHARS", 1000):
            self.review(answer={"reply": "One"})
            self.assertEqual(self.payload["owner_history"]["complete_from"], "00003")
            rows.extend(message(n, "x" * 300) for n in range(6, 9))
            self.review("two", answer={"reply": "Two"})
            self.assertEqual(self.invoke.call_args.args[2], "session-1")
            self.assertEqual(self.payload["owner_history"]["complete_from"], "00003")
            rows.extend(message(n, "x" * 300) for n in range(9, 14))
            self.review("three", answer={"reply": "Three"})
            self.assertEqual(self.invoke.call_args.args[2], "session-1")
            coverage = self.payload["owner_history"]
            self.assertEqual((coverage["complete_from"], coverage["earlier_messages"]), ("00011", 10))

    def test_long_owner_messages_go_whole_inside_the_window(self):
        rows = self.snap["messages"]
        rows.extend([message(2, "a dictated note " * 1500), message(3, "Short reply.")])
        self.assertGreater(len(rows[1]["text"]), 20000)
        self.review(answer={"reply": "One"})
        self.assertEqual(self.payload["owner_messages"], [{"at": m["at"], "text": m["text"]} for m in rows])
        self.assertEqual(self.payload["owner_history"]["complete_from"], "00001")

    def test_a_message_too_long_to_hold_whole_starts_the_window_after_it(self):
        rows = self.snap["messages"]
        rows[:] = [message(1, "x" * 300), message(2, "long " * 1000), message(3, "y" * 300), message(4, "z" * 300)]
        with patch.object(astra, "OWNER_WINDOW_CHARS", 1000):
            self.review(answer={"reply": "One"})
            packet = self.payload
            self.assertEqual([m["at"] for m in packet["owner_messages"]], ["00003", "00004"])
            self.assertNotIn("[excerpt omitted]", str(packet["owner_messages"]))
            self.assertEqual(packet["owner_history"]["complete_from"], "00003")
            cut = packet["earlier_owner_excerpts"][-1]
            self.assertEqual(cut["at"], "00002")
            self.assertLess(len(cut["text"]), len(rows[1]["text"]))
            self.assertEqual(packet["owner_history"]["earlier_excerpts_given"],
                             len({m["at"] for m in packet["earlier_owner_excerpts"]}))

            # A resumed session moves the point past a new message it cannot hold whole.
            rows.extend([message(5, "w" * 200), message(6, "later " * 1000), message(7, "v" * 300)])
            self.review("two", answer={"reply": "Two"})
            self.assertEqual(self.invoke.call_args.args[2], "session-1")
            self.assertEqual(self.payload["owner_messages"], [{"at": "00007", "text": "v" * 300}])
            self.assertEqual(self.payload["owner_history"]["complete_from"], "00007")
            self.assertEqual(self.payload["earlier_owner_excerpts"][-1]["at"], "00006")

            # The newest message alone exceeds the budget: nothing is claimed whole.
            rows.append(message(8, "huge " * 1000))
            self.review("three", answer={"reply": "Three"})
            self.assertEqual(self.payload["owner_messages"], [])
            self.assertIsNone(self.payload["owner_history"]["complete_from"])
            self.assertEqual(self.payload["earlier_owner_excerpts"][-1]["at"], "00008")

    def test_a_session_from_before_whole_messages_claims_only_new_ones(self):
        self.review(answer={"reply": "One"})
        state = json.loads((self.folder / "state.json").read_text())
        state["history_from"] = state.pop("whole_from")
        (self.folder / "state.json").write_text(json.dumps(state))
        self.snap["messages"].append(message(2, "Keep the cuffs still."))
        self.review("two", answer={"reply": "Two"})
        self.assertEqual(self.invoke.call_args.args[2], "session-1")
        self.assertEqual(self.payload["owner_history"]["complete_from"], "00002")
        self.review("three", answer={"reply": "Three"})
        self.assertEqual(self.payload["owner_history"]["complete_from"], "00002")

    def test_stopped_workers_reach_the_advisor(self):
        home = self.folder / "home"
        (home / "userdata").mkdir(parents=True)
        db = sqlite3.connect(home / "userdata/statev2.sqlite")
        db.executescript("""
            CREATE TABLE orchestration_v2_projection_runs
                (run_id, thread_id, ordinal, status, requested_at, completed_at, payload_json);
            CREATE TABLE orchestration_v2_projection_threads
                (thread_id, title, updated_at, deleted_at, archived_at, payload_json);
            CREATE TABLE orchestration_v2_projection_subagents
                (subagent_id, thread_id, child_thread_id, status, started_at, completed_at);
        """)
        at = astra.datetime.now(astra.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        for parent, child, status in (("seat", "fitter", "failed"), ("calm", "helper", "completed"),
                                      ("seat", "builder", "running")):
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,?,?,NULL,NULL,'{}')",
                       (child, "Worker " + child, at))
            db.execute("INSERT INTO orchestration_v2_projection_subagents VALUES (?,?,?,'running',?,NULL)",
                       ("s-" + child, parent, child, at))
            db.execute("INSERT INTO orchestration_v2_projection_runs VALUES (?,?,1,?,?,?,'{}')",
                       ("r-" + child, child, status, at, at))
        db.commit()
        db.close()
        lines = astra.stopped_workers(home, "seat")
        self.assertEqual(len(lines), 1)
        self.assertIn("Worker fitter", lines[0])
        self.invoke.return_value = ("session-1", json.dumps({"reply": "Sent."}), {})
        stopped, running = astra.seat_workers(home, "seat")
        self.assertEqual(stopped, lines)
        self.assertEqual(len(running), 1)
        self.assertRegex(running[0], r"^Worker builder: running since .+ UTC, 0 h 0 min$")
        astra.review(self.folder, self.snap, "Opus", "draft", [], workers=lines, running=running)
        self.assertEqual(self.payload["workers_the_record_shows_stopped_unknown_to_the_seat"], lines)
        self.assertEqual(self.payload["workers_this_seat_has_running_now"], running)
        # A seat whose workers are fine, or an unreadable record, adds nothing.
        self.assertIsNone(astra.stopped_workers(home, "calm"))
        self.assertEqual(astra.seat_workers(home, "calm"), (None, None))
        self.assertIsNone(astra.stopped_workers(self.folder / "missing", "seat"))
        with patch.object(astra, "sibling", side_effect=ImportError("gone")):
            self.assertIsNone(astra.stopped_workers(home, "seat"))
        astra.review(self.folder, self.snap, "Opus", "draft 2", [], workers=None)
        self.assertNotIn("workers", " ".join(self.payload))

    def test_owner_words_that_arrive_during_the_writing_are_returned(self):
        before = {"messages": [message(1, "Make the cuffs wider.")]}
        after = {"messages": before["messages"] + [message(2, "Actually leave the cuffs.")]}
        with patch.object(astra, "conversation", return_value=after):
            late = astra.arrived_since(self.folder, "seat", before)
        self.assertEqual([m["text"] for m in late], ["Actually leave the cuffs."])
        with patch.object(astra, "conversation", return_value=before):
            self.assertIsNone(astra.arrived_since(self.folder, "seat", before))
        with patch.object(astra, "conversation", side_effect=OSError("gone")):
            self.assertIsNone(astra.arrived_since(self.folder, "seat", before))
        self.assertIsNone(astra.arrived_since(self.folder, "seat", None))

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

    def test_a_stamp_ahead_of_the_clock_is_held_before_the_advisor(self):
        import io, os, sys
        from datetime import datetime, timedelta, timezone
        ahead = (datetime.now(timezone.utc) + timedelta(minutes=6)).strftime("%H:%MZ")
        stdin = Mock(buffer=io.BytesIO(f"Checked 09:00–{ahead}.".encode()))
        with tempfile.TemporaryDirectory() as home, \
                patch.dict(os.environ, {"T3CODE_THREAD_ID": "seat", "T3CODE_HOME": home}), \
                patch.object(sys, "argv", ["astra_reply.py"]), patch.object(sys, "stdin", stdin), \
                patch.object(sys, "stderr", io.StringIO()) as err, patch.object(astra, "review") as review:
            with self.assertRaises(SystemExit) as stop:
                astra.main()
        self.assertEqual(stop.exception.code, 3)
        self.assertIn(f"gives the clock as, {ahead}", err.getvalue())
        review.assert_not_called()

    def test_the_advisor_is_handed_the_same_times(self):
        self.review("Stopped at 23:5xZ.", answer={"reply": "Stopped."})
        self.assertEqual(self.payload["draft_times_later_than_now_or_with_a_digit_left_open"], ["23:5xZ"])
        self.review("Stopped it.", answer={"reply": "Stopped."})
        self.assertNotIn("draft_times_later_than_now_or_with_a_digit_left_open", self.payload)

    def test_different_entry_points_and_pending_owner_choice(self):
        self.review(consult=True, answer={"ask_owner": "Which outcome matters for Monday?"})
        self.snap["messages"].append(message(2, "The offline gallery for Monday."))
        self.review(consult=True, answer={"proceed": "Fits the deadline."})
        self.assertEqual(self.invoke.call_args.args[2], "session-1")
        self.review(answer={"reply": "The offline build will be ready Monday."})
        self.assertEqual(self.payload["mode"], "write owner reply")
        self.assertRegex(self.payload["now"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        with self.assertRaises(ValueError):
            self.review("wrong mode", answer={"proceed": "ok"})
        with self.assertRaises(ValueError):
            self.review("two keys", answer={"ask_owner": "which?", "reply": "done"})

    def test_migration_ingested_chatter_and_recovery_after_failure(self):
        (self.folder / "state.json").write_text(json.dumps({"session": "mixed", "history": ["old"]}))
        self.review(answer={"reply": "Ready"})
        self.assertIsNone(self.invoke.call_args.args[2])
        self.invoke.side_effect = RuntimeError("lost connection")
        with self.assertRaises(RuntimeError):
            self.review("retry me")
        self.assertEqual((self.folder / (astra.digest("retry me") + ".txt")).read_text(), "retry me")
        self.invoke.side_effect = None
        self.review("retry me", answer={"reply": "Ready"})
        self.assertIsNone(self.invoke.call_args.args[2])
        self.review("without projection", snapshot=False, answer={"check": "Recover the owner decision"})
        self.assertIn("unavailable", self.payload["context_status"])
        self.assertNotIn("owner_history", self.payload)
        self.review("recovered", answer={"reply": "It was verified."})
        self.assertIsNone(self.invoke.call_args.args[2])

    def test_runs_as_the_account_the_provider_names(self):
        settings = self.folder / "userdata/settings.json"
        settings.parent.mkdir()
        for config, home in (({}, "unchanged"), ({"homePath": " /direct "}, "/direct"),
                             ({"homePath": "/direct", "shadowHomePath": "/overlay"}, "/overlay")):
            settings.write_text(json.dumps({"providerInstances": {"codex": {
                "config": {"binaryPath": "/bin/codex", **config}}}}))
            with patch.dict(astra.os.environ, {"CODEX_HOME": "unchanged"}):
                self.assertEqual(astra.codex_command(self.folder), ["/bin/codex"])
                self.assertEqual(astra.os.environ["CODEX_HOME"], str(Path(home)))

    def test_an_owner_command_replaces_codex(self):
        override = self.folder / "astra-reply/command.json"
        override.parent.mkdir()
        override.write_text(json.dumps(["/usr/bin/python3", "-I", "/opt/bridge.py"]))
        with patch.dict(astra.os.environ, {"CODEX_HOME": "unchanged"}):
            self.assertEqual(astra.codex_command(self.folder), ["/usr/bin/python3", "-I", "/opt/bridge.py"])
            self.assertEqual(astra.os.environ["CODEX_HOME"], "unchanged")
        override.write_text("[]")
        with self.assertRaises(ValueError):
            astra.codex_command(self.folder)

    def test_a_refused_turn_gives_the_provider_reason(self):
        limit = "You've hit your usage limit. Try again on the 12th."
        events = [{"type": "thread.started", "thread_id": "x"}, {"type": "error", "message": limit},
                  {"type": "turn.failed", "error": {"message": limit}}]
        refused = Mock(returncode=1, stderr=b"", stdout="\n".join(map(json.dumps, events)).encode() + b"\nnot json\n")
        silent = Mock(returncode=3, stderr=b" ", stdout=b"")
        with patch.object(astra.subprocess, "run", side_effect=[refused, silent]):
            with self.assertRaises(RuntimeError) as raised:
                invoke(["codex"], self.folder, None, {})
            self.assertEqual(str(raised.exception), "Codex failed: " + limit)
            with self.assertRaisesRegex(RuntimeError, "exit status 3 with no message"):
                invoke(["codex"], self.folder, None, {})

    def test_invisible_characters_do_not_reach_the_owner(self):
        thread = "00000000-0000-4000-8000-000000000001"
        events = [{"type": "thread.started", "thread_id": thread}, {"type": "turn.completed", "usage": {}}]

        def run(args, **kwargs):
            (kwargs["cwd"] / "last-reply.txt").write_text("\ufeff[film](\u200b/home/a\u2060b.mp4) \u200d\n", encoding="utf-8")
            return Mock(returncode=0, stderr=b"", stdout="\n".join(map(json.dumps, events)).encode())

        with patch.object(astra.subprocess, "run", side_effect=run):
            self.assertEqual(invoke(["codex"], self.folder, None, {}), (thread, "[film](/home/ab.mp4) \u200d", {}))

    def test_refresh_after_draft_traffic_finishes_a_decision(self):
        with patch.object(astra, "DRAFT_REFRESH_CHARS", 4):
            self.review("long draft", consult=True, answer={"check": "Inspect the source."})
            self.review("checked", consult=True, answer={"reconsider": "It changes the scope."})
            self.assertEqual(self.invoke.call_args.args[2], "session-1")
            self.review("correction", answer={"reply": "We kept the agreed scope."})
            self.assertEqual(self.invoke.call_args.args[2], "session-1")
            self.assertNotIn("your_last_answer_before_this_session", self.payload)
            self.review("new plan", consult=True, answer={"proceed": "Fits the scope."})
            self.assertIsNone(self.invoke.call_args.args[2])
            # The fresh session is handed the answer it would otherwise not have seen.
            carried = self.payload["your_last_answer_before_this_session"]
            self.assertEqual(carried["reply"], "We kept the agreed scope.")
            self.assertEqual(set(carried), {"at", "reply"})
            # Without owner history there is no session to refresh and nothing is carried.
            self.review("no history", answer={"reply": "Noted."}, snapshot=False)
            self.assertNotIn("your_last_answer_before_this_session", self.payload)

    def test_open_owner_notes_reach_the_advisor(self):
        folder = self.folder / "home/workflow-support/owner-notes"
        folder.mkdir(parents=True)
        def note(i, thread="example-parent", state="open"):
            return {"id": i, "part": "collar", "thread": thread, "message": f"m{i}",
                    "at": f"2026-12-08T{i:02}:00:00.000Z", "text": f"note {i} " + "x" * 400, "point": None,
                    "reference": None, "state": state, "closed_by": None, "answers": []}
        notes = [note(i) for i in range(1, 40)] + [note(40, state="accepted"), note(41, thread="elsewhere")]
        (folder / "jacket.json").write_text(json.dumps({"subject": "jacket", "notes": notes}))
        field = astra.owner_notes(self.folder / "home", "example-parent")
        self.assertEqual(field["notes"][0]["id"], 39)
        self.assertNotIn(40, [n["id"] for n in field["notes"]])
        self.assertNotIn(41, [n["id"] for n in field["notes"]])
        self.assertTrue(all(len(n["text"]) == 300 and n["state"] == "open" and n["subject"] == "jacket"
                            for n in field["notes"]))
        self.assertLessEqual(len(json.dumps(field["notes"])), 6000)
        self.assertEqual(field["left_out"] + len(field["notes"]), 39)
        self.assertGreater(field["left_out"], 0)
        self.invoke.return_value = ("session-1", json.dumps({"reply": "Sent."}), {})
        astra.review(self.folder, self.snap, "Opus", "draft", [], notes=field)
        self.assertEqual(self.payload["open_owner_notes"], field["notes"])
        self.assertEqual(self.payload["open_owner_notes_left_out"], field["left_out"])
        # A thread without notes, an unreadable list, or no owner history adds nothing.
        self.assertIsNone(astra.owner_notes(self.folder / "home", "no-notes"))
        (folder / "jacket.json").write_text("{broken")
        self.assertIsNone(astra.owner_notes(self.folder / "home", "example-parent"))
        astra.review(self.folder, self.snap, "Opus", "draft 2", [], notes=None)
        self.assertNotIn("open_owner_notes", self.payload)
        astra.review(self.folder, None, "Opus", "draft 3", [], notes=field)
        self.assertNotIn("open_owner_notes", self.payload)


class ProgrammeFinishTest(unittest.TestCase):
    """Real native advisor entry, programme store and T3 fixture. No model or live inbox."""
    def setUp(self):
        fixture = runpy.run_path(str(Path(__file__).with_name("work-programme-test.py")))
        self.row = fixture["row"]
        self.f = f = fixture["Programme"]()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.db.execute("""ALTER TABLE orchestration_v2_projection_turn_items ADD COLUMN turn_item_id
            AS ('turn-item:message:' || json_extract(payload_json,'$.messageId'))""")
        f.pair(2, "Check the blue draft.", "Testing.", state="running")
        f.db.commit()
        registry = f.home/"workflow-support/registry.json"
        profile = dict(projectAdvisors=dict(scratchProject="scratch", passages=["registered"]))
        registry.write_text(json.dumps({**json.loads(registry.read_text()), "architectProfile":profile}))
        (f.home/"userdata/settings.json").write_text('{"providerInstances":{"codex":{"driver":"codex"}}}')
        self.enterContext(patch.dict(astra.os.environ, T3CODE_HOME=str(f.home), T3CODE_THREAD_ID="lead",
                                     CODEX_THREAD_ID="native", clear=True))
        self.invoke = self.enterContext(patch.object(astra, "invoke"))

    def ask(self, draft="Checked the cold reopen.", *, finish=True, verdict="ready", during=None):
        def answer(*args, **kwargs):
            if during:
                during()
            return "session", json.dumps({verdict:"Reviewed."}), {}
        self.invoke.side_effect = answer
        output = io.StringIO()
        args = ["astra_reply.py","--advise"] + (["--finish"] if finish else [])
        with (patch.object(astra.sys, "argv", args), patch.object(astra.sys, "stdout", output),
              patch.object(astra.sys, "stdin", io.TextIOWrapper(io.BytesIO(draft.encode())))):
            astra.main()
        return json.loads(output.getvalue())

    def test_only_ready_reviews_new_input_and_never_closes_items(self):
        self.f.seed(self.row(), self.row("bench","paused"))
        before = self.f.view(action="review")
        self.ask(finish=False, verdict="proceed")
        self.assertNotIn("private_work_record", self.invoke.call_args.args[3])
        self.assertIn("reconsider", self.ask("Still checking.", verdict="reconsider"))
        self.assertEqual(before, self.f.view(action="review"))
        self.assertIn("ready", self.ask())
        self.assertEqual(self.invoke.call_count, 3)
        record = self.invoke.call_args.args[3]["private_work_record"]
        self.assertIn("Check the blue draft.", record)
        self.assertNotIn("bench", record)
        self.assertNotIn("Check the blue draft.", self.f.view(action="review")["context"])
        self.assertIn("bench [paused]", self.f.view("open"))
        self.assertIn("restore [open]", self.f.view("open"))

    def test_active_blocks_even_cached_approval_and_revision_invalidates_it(self):
        self.f.seed(self.row("restore","active"))
        before = self.f.view(action="review")
        for _ in range(2):
            result = self.ask()
            self.assertNotIn("ready", result)
            self.assertIn("restore", result["reconsider"])
        self.assertEqual(self.invoke.call_count, 1)
        self.assertIn("cold reopen", self.invoke.call_args.args[3]["private_work_record"])
        self.assertEqual(before, self.f.view(action="review"))
        self.f.view(action="update", body=dict(revision=before["revision"], items=[
            dict(id="restore",status="waiting",detail="The blue draft is missing.",
                 next="Check the new file when supplied.",sources=["run:2"])]))
        self.assertIn("ready", self.ask())
        self.assertEqual(self.invoke.call_count, 2)

    def test_late_correction_invalidates_verdict(self):
        self.f.seed()
        def correction():
            self.f.pair(3, "Actually check red.", "Checking.")
            self.f.db.commit()
        result = self.ask(during=correction)
        self.assertNotIn("ready", result)
        self.assertIn("reconsider", result)
        self.assertIn("Actually check red.", result["owner_wrote_while_this_was_written"][0]["text"])
        self.assertIn("Check the blue draft.", self.f.view(action="review")["context"])

    def test_work_changed_during_review_invalidates_same_turn(self):
        self.f.seed()
        before = self.f.view(action="review")
        def activate():
            self.f.view(action="update", body=dict(revision=before["revision"], items=[
                dict(id="restore",status="active",sources=["run:2"])]))
        self.assertIn("reconsider", self.ask(during=activate))
        self.assertIn("Check the blue draft.", self.f.view(action="review")["context"])
        self.assertIn("restore", self.ask()["reconsider"])
        self.assertEqual(self.invoke.call_count, 2)

    def test_partial_review_cannot_be_acknowledged(self):
        self.f.seed()
        self.f.db.execute("""UPDATE orchestration_v2_projection_messages SET
            payload_json=json_set(payload_json,'$.text',?) WHERE message_id='u2'""", ("check "*800,))
        before = self.f.view(action="review")
        self.assertTrue(before["partial"])
        self.assertIn("show review", self.ask()["reconsider"])
        self.assertEqual(before, self.f.view(action="review"))

    def test_interrupted_or_unreadable_turn_stays_unchecked(self):
        self.f.seed()
        snap = astra.conversation(self.f.home,"lead")
        with (patch.object(astra,"conversation",side_effect=[snap,sqlite3.OperationalError("offline")]),
              self.assertRaisesRegex(RuntimeError,"Recheck owner input")):
            self.ask()
        def interrupt():
            self.f.db.execute("UPDATE orchestration_v2_projection_runs SET status='interrupted' WHERE ordinal=2")
            self.f.db.commit()
        with self.assertRaisesRegex(RuntimeError, "Recheck owner input"):
            self.ask("Changed draft.", during=interrupt)
        self.assertIn("Check the blue draft.", self.f.view(action="review")["context"])

    def test_unenrolled_finish_unchanged(self):
        (self.f.home/"workflow-support/programme").mkdir()
        self.assertEqual(self.ask(), {"ready":"Reviewed."})
        self.assertNotIn("private_work_record", self.invoke.call_args.args[3])

    def test_other_session_cannot_review_enrolled_record(self):
        self.f.seed()
        before = self.f.view(action="review")
        with (patch.dict(astra.os.environ, CODEX_THREAD_ID="unrelated"),
              self.assertRaisesRegex(RuntimeError, "binding unavailable")):
            self.ask()
        self.invoke.assert_not_called()
        self.assertEqual(before, self.f.view(action="review"))


if __name__ == "__main__":
    unittest.main()
