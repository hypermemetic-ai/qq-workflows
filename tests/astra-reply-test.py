"""Checks for appending only new owner-visible context to the right Codex session."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

module_path = (Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect"
               / "scripts/astra_reply.py")
spec = importlib.util.spec_from_file_location("astra_reply", module_path)
astra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(astra)


class ReplyTest(unittest.TestCase):
    def test_window_slide_note_retry_and_gap(self):
        rows = [{"role": "user", "text": str(n)} for n in range(30)]
        snapshot = {"thread": {"latestRunId": "first"}, "messages": rows}
        with tempfile.TemporaryDirectory() as tmp, patch.object(astra, "invoke") as invoke:
            folder = Path(tmp) / "parent"
            invoke.return_value = ("session-1", '{"reply":"Astra’s text"}', {"input_tokens": 100})
            first = astra.review(folder, snapshot, "Fable", "original", [])
            self.assertEqual(Path(first["draft_path"]).read_text(), "original")
            self.assertIsNone(invoke.call_args.args[2])
            self.assertEqual(len(invoke.call_args.args[3]["new_messages"]), 30)
            rows[:] = rows[2:] + [{"role": "assistant", "text": first["reply"] + "\nA caveat"},
                                 {"role": "user", "text": "Next question"}]
            snapshot["thread"]["latestRunId"] = "second"
            invoke.return_value = ("session-1", '{"reply":"Next reply"}', {"input_tokens": 215})
            second = astra.review(folder, snapshot, "Opus", "next", [])
            session, payload = invoke.call_args.args[2:]
            self.assertEqual(session, "session-1")
            self.assertEqual(payload["architect"], "Opus")
            self.assertEqual([m["text"] for m in payload["new_messages"]],
                             ["[Astra’s preceding reply]\nA caveat", "Next question"])
            self.assertEqual(second["usage"]["input_tokens"], 115)
            self.assertEqual(astra.review(folder, snapshot, "Opus", "next", []), second)
            self.assertEqual(invoke.call_count, 2)
            rows[:] = [{"role": "user", "text": "A different history"}]
            astra.review(folder, snapshot, "Opus", "next", [])
            self.assertIsNone(invoke.call_args.args[2])

    def test_private_check_then_inconclusive_answer(self):
        snapshot = {"thread": {"latestRunId": "one"}, "messages": []}
        with tempfile.TemporaryDirectory() as tmp, patch.object(astra, "invoke") as invoke:
            folder = Path(tmp)
            invoke.side_effect = [
                ("session-1", '{"check":"Reopen the kick pose."}', {}),
                ("session-1", '{"reply":"The kick is still unverified. Opus will retry."}', {}),
            ]
            check = astra.review(folder, snapshot, "Fable", "Every pose works.", [])
            self.assertNotIn("reply", check)
            self.assertEqual(check["check"], "Reopen the kick pose.")
            snapshot["messages"].append({"role": "assistant", "text": "Earlier status"})
            final = astra.review(folder, snapshot, "Opus", "Reopen failed. Retry from original.", [])
            self.assertIn("unverified", final["reply"])
            self.assertEqual(invoke.call_args.args[2], "session-1")

    def test_interrupted_append_reseeds_from_parent(self):
        snapshot = {"thread": {"latestRunId": "one"},
                    "messages": [{"role": "user", "text": "First question"}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(astra, "invoke") as invoke:
            folder = Path(tmp) / "parent"
            invoke.return_value = ("session-1", '{"reply":"First reply"}', {})
            astra.review(folder, snapshot, "Fable", "draft", [])
            invoke.side_effect = RuntimeError("Lost connection")
            with self.assertRaises(RuntimeError):
                astra.review(folder, snapshot, "Fable", "changed draft", [])
            saved = folder / (astra.digest("changed draft") + ".txt")
            self.assertEqual(saved.read_text(), "changed draft")
            invoke.side_effect = None
            invoke.return_value = ("session-2", '{"reply":"Second reply"}', {})
            astra.review(folder, snapshot, "Fable", "changed draft", [])
            self.assertIsNone(invoke.call_args.args[2])
            self.assertEqual(invoke.call_args.args[3]["new_messages"], snapshot["messages"])


if __name__ == "__main__":
    unittest.main()
