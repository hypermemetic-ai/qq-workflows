"""A local advisor switch must preserve open work and keep private advice separate."""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4


script = Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect/scripts/astra_reply.py"
spec = importlib.util.spec_from_file_location("astra_reply", script)
astra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(astra)
UNSUPPORTED = (b"Error: thread/resume: thread/resume failed: "
               b"list_turns is not supported yet (code -32601)\r\n")


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.folder = self.home / "astra-replies" / astra.digest("lead")
        self.selector = self.home / "astra-reply/advisor.json"
        self.selector.parent.mkdir()
        self.selector.with_name("command.json").write_text('["writer"]')
        (self.home / "userdata").mkdir()
        (self.home / "userdata/settings.json").write_text(json.dumps({"providerInstances": {
            "codex": {"config": {"binaryPath": "direct", "shadowHomePath": "advisor-home"}}}}))
        self.enterContext(patch.dict(astra.os.environ, T3CODE_HOME=str(self.home),
                                     T3CODE_THREAD_ID="lead", CODEX_HOME="writer-home"))
        self.lead = astra.CaseReporter(self.home, "lead", advice_only=True,
                                       goal={"status": "active", "objective": "Fit"})
        self.lead.history = [{"goal": {"objective": "Initial fit"}}]
        self.lead.recent = Mock(return_value=["earlier incident"])
        self.lead.enqueue = Mock()
        self.snapshot = {"thread": {"latestRunId": "run"},
                         "messages": [{"id": "1", "at": "01", "text": "Keep the sleeve."}]}
        self.notes = {"notes": ["unchanged sleeve"], "left_out": 0}
        self.fable = self.enterContext(patch.object(astra, "fable_advice"))
        self.fable.return_value = ("fable", '{"check":"Check the cuff."}', {})
        self.process = self.enterContext(patch.object(astra.subprocess, "run", side_effect=self.codex))
        self.answer = {"proceed": "proceed"}
        self.sid = str(uuid4())

    def codex(self, args, **kwargs):
        self.assertIn(args[0], ("direct", "writer"))
        self.assertEqual(args[args.index("--model") + 1], "gpt-6.3-astra")
        self.assertIn('model_reasoning_effort="high"', args)
        writer = args[0] == "writer"
        self.assertEqual(astra.os.environ["CODEX_HOME"], "writer-home" if writer else "advisor-home")
        answer = {"reply": "Wording."} if writer else self.answer
        Path(args[args.index("-o") + 1]).write_text(json.dumps(answer))
        events = [{"type": "thread.started", "thread_id": str(uuid4()) if writer else self.sid},
                  {"type": "turn.completed"}]
        return Mock(returncode=0, stdout=b"\n".join(json.dumps(event).encode() for event in events))

    def enable(self):
        self.selector.write_text('{"effort":"high","model":"gpt-6.3-astra"}')

    def review(self, draft="Initial draft", **options):
        return astra.review(self.folder, self.snapshot, "Lead", draft, None, reporter=self.lead,
                            notes=self.notes, **options)

    def test_open_question_and_outbox_survive_failure_then_handoff_and_rollback(self):
        self.lead.enqueue.side_effect = OSError("outbox unavailable")
        finding = {"topic": "cuff", "finding": "The requested cuff is missing."}
        self.fable.return_value = ("fable", json.dumps({"reconsider": "Check the cuff.",
                                                      "workflow_case": finding}), {})
        self.review()
        self.enable()
        self.snapshot["messages"].append({"id": "2", "at": "02", "text": "Keep the cuff."})
        self.lead.recent.side_effect = OSError("outbox unavailable")
        self.process.side_effect = RuntimeError("direct unavailable")
        with self.assertRaisesRegex(RuntimeError, "direct unavailable"):
            self.review("Retry")
        self.assertEqual(astra.os.environ["CODEX_HOME"], "writer-home")
        self.process.side_effect = self.codex
        self.answer = {"ask_owner": "Which fabric?", "workflow_case": dict(finding, topic="fabric")}
        self.assertEqual(self.review("Retry")["ask_owner"], "Which fabric?")
        self.fable.assert_called_once()
        self.assertNotIn("resume", self.process.call_args.args[0])
        packet = json.loads(self.process.call_args.kwargs["input"])
        prior = packet["unresolved_from_previous_advisor"]
        self.assertEqual(prior["advisor"], astra.ADVISOR)
        self.assertEqual(prior["draft"], "Initial draft")
        self.assertEqual(prior["reconsider"], "Check the cuff.")
        self.assertEqual([m["at"] for m in packet["owner_messages"]], ["01", "02"])
        self.assertEqual(packet["lead_goal_at_last_sync"], self.lead.goal)
        self.assertEqual(packet["prior_goal_observations"], self.lead.history)
        self.assertEqual(packet["open_owner_notes"], self.notes["notes"])
        self.assertCountEqual(packet["recent_case_topics"], ["earlier incident", "cuff"])
        self.lead.enqueue.reset_mock(side_effect=True)
        self.answer = {"ask_owner": "Which fabric?"}
        self.review("Next")
        self.assertEqual(self.process.call_args.args[0][-3:], ["resume", self.sid, "-"])
        self.assertEqual([c.args[0]["advisor"] for c in self.lead.enqueue.call_args_list],
                         ["Fable", "Astra"])
        self.selector.unlink()
        self.review("Next")
        self.assertIsNone(self.fable.call_args.args[1])
        self.assertEqual(self.fable.call_args.args[2]["unresolved_from_previous_advisor"]["ask_owner"],
                         "Which fabric?")

    def test_settled_verdict_never_closes_a_fresh_review_of_the_same_draft(self):
        self.fable.return_value = ("fable", '{"ready":"Old verdict."}', {})
        self.review(finish=True)
        self.enable()
        self.answer = {"reconsider": "Look again."}
        self.assertIn("reconsider", self.review(finish=True))
        self.assertNotIn(b"Old verdict.", self.process.call_args.kwargs["input"])
        self.assertNotIn("resume", self.process.call_args.args[0])

    def test_corrected_owner_history_invalidates_the_old_question(self):
        self.review()
        self.note()
        self.snapshot["messages"][0]["text"] = "Replace the sleeve."
        self.enable()
        self.review()
        self.assertNotIn(b"Check the cuff.", self.process.call_args.kwargs["input"])
        self.assertNotIn(b"prior_advisor_context", self.process.call_args.kwargs["input"])

    def note(self, thread="lead", context="Keep the original cuff."):
        (self.folder / "handoff.json").write_text(json.dumps(dict(thread=thread, context=context)))

    def test_curated_note_survives_brief_change_and_unsupported_resume_only(self):
        self.review()
        self.note()
        self.enable()
        self.lead.draft_checks = ["Check the revision."]
        self.answer = {"check": "Which revision?"}
        self.review("First direct")
        packet = json.loads(self.process.call_args.kwargs["input"])
        self.assertEqual(packet["prior_advisor_context"], "Keep the original cuff.")
        self.assertNotIn("unresolved_from_previous_advisor", packet)
        (self.folder / "handoff.json").unlink()
        self.review("Second direct")
        self.assertNotIn(b"prior_advisor_context", self.process.call_args.kwargs["input"])

        def unsupported(args, **kwargs):
            if "resume" in args:
                return Mock(returncode=1, stdout=b"", stderr=UNSUPPORTED)
            return self.codex(args, **kwargs)

        self.process.side_effect = unsupported
        for draft, previous in (("Third", "Second direct"), ("Fourth", "Third")):
            self.process.reset_mock()
            self.review(draft)
            resume, fresh = self.process.call_args_list
            self.assertIn("resume", resume.args[0])
            self.assertNotIn("resume", fresh.args[0])
            packet = json.loads(fresh.kwargs["input"])
            self.assertEqual(packet["owner_messages"][0]["text"], "Keep the sleeve.")
            self.assertEqual(packet["prior_advisor_context"], "Keep the original cuff.")
            self.assertEqual(packet["your_last_answer_before_this_session"]["draft"], previous)
            self.assertEqual(packet["your_last_answer_before_this_session"]["check"], "Which revision?")
        self.lead.draft_checks = ["A later change."]
        self.review("Ordinary refresh")
        self.assertNotIn(b"prior_advisor_context", self.process.call_args.kwargs["input"])
        self.fable.assert_called_once()

    def test_unrelated_failure_or_started_turn_must_not_be_replayed(self):
        self.enable()
        self.review()
        for stderr, stdout in ((b"connection failed", b""), (UNSUPPORTED, b'{"type":"thread.started"}')):
            self.process.reset_mock()
            self.process.side_effect = lambda *args, **kw: Mock(returncode=1, stdout=stdout, stderr=stderr)
            with self.assertRaisesRegex(RuntimeError, "Codex failed"):
                self.review("Revision")
            self.process.assert_called_once()
            self.assertIn("resume", self.process.call_args.args[0])
            self.process.side_effect = self.codex
            self.review("Rebuild")
        self.fable.assert_not_called()

    def test_invalid_handoff_fails_before_switch(self):
        self.review()
        self.enable()
        for params in ({"thread": "another"}, {"context": " "}, {"context": "x" * 4001}):
            self.note(**params)
            with self.assertRaisesRegex(ValueError, "Invalid advisor handoff"):
                self.review()
        self.process.assert_not_called()
        self.fable.assert_called_once()

    def test_unverified_draft_cannot_be_sent(self):
        draft = Path(self.review()["draft_path"])
        draft.write_text("replacement data")
        self.enable()
        self.review("Revision")
        payload = json.loads(self.process.call_args.kwargs["input"])
        self.assertIsNone(payload["unresolved_from_previous_advisor"]["draft"])

    def test_combined_writer_uses_override_and_receives_no_advice(self):
        self.enable()
        self.lead.needs_writer = True
        self.answer = {"reconsider": "Private observation."}
        output = io.StringIO()
        with (patch.object(astra.CaseReporter, "for_parent", return_value=self.lead),
              patch.object(astra, "conversation", return_value=self.snapshot),
              patch.object(astra, "owner_notes", return_value=self.notes),
              patch.object(astra, "seat_workers", return_value=(None, None)),
              patch.object(astra.sys, "argv", ["astra_reply.py"]),
              patch.object(astra.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"draft"))),
              patch.object(astra.sys, "stdout", output)):
            astra.main()
        self.fable.assert_not_called()
        advice, writer = self.process.call_args_list
        self.assertEqual((advice.args[0][0], writer.args[0][0]), ("direct", "writer"))
        self.assertNotEqual(advice.kwargs["cwd"], writer.kwargs["cwd"])
        self.assertNotIn(b"Private observation.", writer.kwargs["input"])
        self.assertEqual(json.loads(output.getvalue())["private_advice"], self.answer)

    def test_invalid_choice_calls_neither_provider(self):
        for value in ('[]', '{', '{}', '{"model":"gpt-6.3-astra","effort":"medium"}',
                      '{"model":"unknown","model":"gpt-6.3-astra","effort":"high"}'):
            self.selector.write_text(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.review()
        self.fable.assert_not_called()
        self.process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
