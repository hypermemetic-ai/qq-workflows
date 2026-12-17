"""Synthetic rollouts and a disposable local Git object store, no model calls."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import change_record as c


def row(kind, **p):
    return json.dumps(dict(timestamp="2026-03-03T14:02:01Z", type=kind, payload=p)) + "\n"


def msg(role, item, text, phase=None):
    return row("response_item", type="message", id=item, role=role, phase=phase,
               internal_chat_message_metadata_passthrough=dict(content_item_kinds=["user.text"]),
               content=[dict(type="input_text" if role == "user" else "output_text", text=text)])


class ChangeRecord(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP"))
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        paths = patch.multiple(c, HOME=root / "codex", STORE=root / "records")
        paths.start()
        self.addCleanup(paths.stop)
        self.parent, self.child = str(uuid4()), str(uuid4())
        folder = c.HOME / "sessions/2026/03/03"
        folder.mkdir(parents=True)
        self.design = folder / ("rollout-design-" + self.parent + ".jsonl")
        self.work = folder / ("rollout-work-" + self.child + ".jsonl")
        self.design.write_text(
            row("session_meta", id=self.parent) +
            row("event_msg", type="task_started", turn_id="first") +
            msg("user", "a", "Design a café.") +
            msg("assistant", "b", "Agreed.", "final_answer") +
            row("event_msg", type="task_complete", turn_id="first") +
            row("compacted", message="omit summary " + "x" * 1050000) +
            row("event_msg", type="task_started", turn_id="second") +
            msg("user", "c", "Proceed.") + msg("user", "n", "[T3 Code: omit queue]") +
            row("response_item", type="function_call", id="launch", name="spawn_agent",
                call_id="1", arguments="omit prompt") +
            row("response_item", type="function_call_output", call_id="1",
                output=json.dumps(dict(task_name="/root/do"))))
        self.work.write_text(
            row("session_meta", id=self.child, parent_thread_id=self.parent,
                timestamp="2026-03-03T14:02:02Z", agent_path="/root/do",
                subagent_history_start_ordinal=3) +
            row("event_msg", type="task_started", turn_id="first") +
            msg("user", "c", "omit inherited context") +
            row("event_msg", type="task_started", turn_id="local", root_turn_id="second") +
            row("response_item", type="agent_message", id="m", text="omit private") +
            row("response_item", type="reasoning", id="r", text="omit reasoning") +
            msg("developer", "d", "omit environment") +
            msg("assistant", "e", "Password: omit test value", "commentary") +
            row("response_item", type="custom_tool_call", name="exec", id="t", input="omit tool") +
            row("response_item", type="custom_tool_call_output", id="o", output="omit output") +
            msg("assistant", "f", "Executed.", "final_answer") +
            row("event_msg", type="task_complete", turn_id="local"))

    def test_privacy_and_durability(self):
        record = c.capture(self.parent, "first")
        self.assertEqual(record, c.capture(self.parent, "first", [self.child]))
        self.assertEqual([e["item"] for e in record["design"]["events"]], ["a", "b", "c"])
        self.assertEqual(record["design"]["events"][0]["text"], "Design a café.")
        self.assertEqual([e["item"] for e in record["work"][0]["events"]], ["m", "e", "t", "f"])
        self.assertEqual(record["work"][0]["events"][-1]["text"], "Executed.")
        self.assertNotIn("omit ", json.dumps(record))
        digest = c.archive(record)
        self.assertEqual(c.archive(record), digest)
        self.design.unlink()
        self.work.unlink()
        self.assertEqual(c.read(digest), record)
        file = c.STORE / (digest + ".json")
        self.assertFalse((c.STORE.stat().st_mode | file.stat().st_mode) & 0o077)
        file.write_text("{}")
        with self.assertRaises(ValueError):
            c.read(digest)
        with self.assertRaises(ValueError):
            c.archive(record)

    def test_later_owner_input(self):
        initial = c.archive(c.capture(self.parent))
        with self.assertRaisesRegex(ValueError, "snapshot"):
            c.check(c.archive(c.capture(self.parent, partial=True)))
        c.check(initial)
        with self.design.open("a") as f:
            f.write(msg("user", "correction", "Change the color."))
        with self.assertRaisesRegex(ValueError, "Owner input changed"):
            c.check(initial)
        for old in (None, "c"):
            with self.assertRaises(ValueError):
                c.capture(self.parent, reconciled=old)
        record = c.capture(self.parent, reconciled="correction")
        self.assertEqual(record["design"]["reconciled"], "correction")
        c.check(c.archive(record))
        with patch.object(c, "design", side_effect=[c.design(self.parent, None), {"events": []}]):
            with self.assertRaisesRegex(ValueError, "Parent changed"):
                c.capture(self.parent, reconciled="correction")

    def test_boundaries(self):
        for wrong in (str(uuid4()), "../bad"):
            with self.assertRaises(ValueError):
                c.capture(self.parent, children=[wrong])
        with self.assertRaises(ValueError):
            c.capture(self.parent, "absent")
        original = self.work.read_text()
        for bad in (original.replace(self.parent, str(uuid4())), original.replace("second", "outside"),
                    original.replace("task_complete", "aborted"), original.replace("final_answer", "partial_answer")):
            self.work.write_text(bad)
            with self.assertRaises(ValueError):
                c.capture(self.parent, children=[self.child])
        self.work.write_text(original.replace("task_complete", "aborted"))
        self.assertFalse(c.capture(self.child, partial=True)["work"][0]["finished"])
        self.design.write_text(self.design.read_text().replace("spawn_agent", "exec"))
        direct = c.capture(self.parent)
        self.assertEqual([j["thread"] for j in direct["work"]], [self.parent])

    def test_staged_commit_and_stale_refusal(self):
        with contextlib.chdir(c.HOME.parent):
            repo = Path("checkout")
            repo.mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                       GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid")
            with patch.dict(os.environ, env, clear=True), contextlib.chdir(repo):
                subprocess.run(["git", "init", "-q"], check=True)
                Path("note").write_text("test")
                subprocess.run(["git", "add", "note"], check=True)
                doc = c.capture(self.parent)
                self.assertEqual(doc["work"][0]["inherited"], ["c"])
                digest = c.archive(doc)
                c.commit_change(doc, digest, "Checked example")
                self.assertEqual(c.read("HEAD"), doc)
                Path("note").write_text("new")
                subprocess.run(["git", "add", "note"], check=True)
                with self.design.open("a") as f:
                    f.write(msg("user", "new", "Wait."))
                with self.assertRaisesRegex(ValueError, "Owner input changed"):
                    c.commit_change(doc, digest, "Obsolete")
                self.assertEqual(c.read("HEAD"), doc)
                doc["work"][0]["inherited"] = []
                with self.assertRaisesRegex(ValueError, "No completed fork"):
                    c.commit_change(doc, c.archive(doc), "Fresh context")

    def test_merge_and_trailer(self):
        base = c.HOME.parent
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=Example", "-c",
                    "user.email=example@example.invalid", *args], cwd=base, env=env, text=True).strip()

        git("init", "-q", "--bare", "demo.git")
        env["GIT_DIR"] = str(base / "demo.git")
        tree = git("hash-object", "-t", "tree", "-w", os.devnull)
        start = git("commit-tree", tree, "-m", "Start")
        record = c.capture(self.parent)
        trailer = c.TRAILER + ": " + c.archive(record)
        result = git("commit-tree", tree, "-p", start, "-m", "Example", "-m", trailer)
        merge = git("commit-tree", tree, "-p", start, "-p", result, "-m", "Merge")
        duplicate = git("commit-tree", tree, "-m", "Example", "-m", trailer + "\n" + trailer)
        with patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(c.read(result), record)
            self.assertEqual(c.read(merge), record)
            c.check(merge)
            self.assertIn(result + " Example", out.getvalue())
            for ref in (start, duplicate):
                with self.assertRaises(ValueError):
                    c.read(ref)


if __name__ == "__main__":
    unittest.main()
