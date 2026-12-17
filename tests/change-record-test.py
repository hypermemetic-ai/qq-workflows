"""Synthetic rollouts and a disposable local Git object store, no model calls."""
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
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

    def handoff_fixture(self):
        root = c.HOME.parent
        projection = root / "t3/userdata"
        projection.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(projection / "statev2.sqlite")) as db:
            db.executescript("""
                CREATE TABLE orchestration_v2_projection_threads(thread_id, project_id);
                INSERT INTO orchestration_v2_projection_threads VALUES ('chat', 'project');
                CREATE TABLE orchestration_v2_projection_provider_threads(
                    thread_id, provider_thread_id, driver, first_run_ordinal, payload_json);
                CREATE TABLE orchestration_v2_projection_runs(
                    thread_id, provider_thread_id, provider_instance_id, ordinal, run_id, payload_json);
                CREATE TABLE orchestration_v2_projection_provider_turns(
                    thread_id, provider_thread_id, run_attempt_id, payload_json);
                CREATE TABLE orchestration_v2_projection_context_handoffs(
                    thread_id, target_run_id, to_provider_thread_id, context_handoff_id, payload_json);
                CREATE TABLE orchestration_v2_projection_messages(
                    thread_id, run_id, message_id, role, created_at, payload_json);
            """)
            native = dict(strength="strong", nativeId=self.parent)
            db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('chat', 'to', 'codex', 3, ?)",
                       (json.dumps(dict(nativeThreadRef=native)),))
            db.execute("INSERT INTO orchestration_v2_projection_provider_turns VALUES ('chat', 'to', 'attempt', ?)",
                       (json.dumps(dict(nativeTurnRef=dict(strength="strong", nativeId="second"))),))
            for n in range(1, 5):
                source = n < 3
                app = dict(activeAttemptId="attempt" if n == 3 else "other", userMessageId="q" + str(n))
                if n == 3:
                    app["contextHandoffId"] = "switch"
                db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('chat', ?, ?, ?, ?, ?)",
                           ("from" if source else "to", "piWorkflows" if source else "codex", n, str(n), json.dumps(app)))
            handoff = dict(status="ready", coveredRunOrdinals={"from": 1, "to": 2}, summaryText="omit summary",
                           delivery=dict(status="injected", nativeThreadId=self.parent, runId="3"))
            db.execute("INSERT INTO orchestration_v2_projection_context_handoffs VALUES ('chat', '3', 'to', 'switch', ?)",
                       (json.dumps(handoff),))
            for order, (run, key, role, text) in enumerate([
                ('1', 'q1', 'user', 'Compare designs'), ('1', 'a1', 'assistant', 'Choose the second'),
                ('1', 'private', 'assistant', 'token: omit private data'),
                ('2', 'q2', 'user', 'Agreed'), ('2', 'a2', 'assistant', 'Switch for implementation'),
                ('3', 'q3', 'user', '.'), ('4', 'q4', 'user', 'omit later topic')]):
                body = dict(createdBy="user" if role == "user" else "agent",
                            creationSource="mobile" if role == "user" else "provider", text=text)
                db.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('chat', ?, ?, ?, ?, ?)",
                           (run, key, role, order, json.dumps(body)))
            db.commit()
        self.design.write_text(self.design.read_text().replace('Proceed.', '.'))
        return projection / 'statev2.sqlite'

    def test_no_guess_at_unproven_source(self):
        with contextlib.closing(sqlite3.connect(self.handoff_fixture())) as db:
            design = c.design(self.parent, None)
            db.execute("DELETE FROM orchestration_v2_projection_messages WHERE run_id IN ('1', '2')")
            self.assertIn('unavailable', c.discussion(db, design, False))
            db.rollback()
            db.execute("UPDATE orchestration_v2_projection_context_handoffs SET target_run_id='foreign'")
            self.assertIn('unavailable', c.discussion(db, design, False))
            db.execute("""UPDATE orchestration_v2_projection_provider_turns
                          SET payload_json=json_set(payload_json, '$.nativeTurnRef.strength', 'weak')""")
            self.assertNotIn('thread', c.discussion(db, design, False))

    def test_handoff_commit_and_offline_archive(self):
        self.handoff_fixture()
        root = c.HOME.parent
        repo = root / "checkout"
        repo.mkdir()
        env = dict(HOME=str(root), PATH=os.environ["PATH"], CODEX_HOME=str(c.HOME), CODEX_THREAD_ID=self.parent,
                   XDG_DATA_HOME=str(root / "data"), T3CODE_HOME=str(root / "t3"), T3CODE_THREAD_ID="chat")

        def run(*args):
            return subprocess.check_output(args, cwd=repo, env=env, stderr=subprocess.PIPE, text=True)

        def record(*args):
            return run(sys.executable, "-IB", c.__file__, *args)

        run("git", "init", "-q")
        (repo / "note").write_text("change")
        run("git", "add", "note")
        env["T3CODE_THREAD_ID"] = "another"
        with self.assertRaises(subprocess.CalledProcessError) as exc:
            record("commit", "-m", "Foreign")
        self.assertIn("Foreign T3 assignment", exc.exception.stderr)
        env["T3CODE_THREAD_ID"] = "chat"
        record("commit", "-m", "Checked change")
        self.assertIn("T3 context pinned", record("check", "HEAD"))
        env["CODEX_THREAD_ID"] = self.child
        with self.assertRaises(subprocess.CalledProcessError) as exc:
            record("check", "HEAD")
        self.assertIn("Wrong Codex session", exc.exception.stderr)
        title, body = record("show", "HEAD").split("\n", 1)
        env["CODEX_THREAD_ID"] = self.parent
        result = json.loads(body)
        self.assertEqual(title, run("git", "rev-parse", "HEAD").strip() + " " + result["description"])
        source = result["design"]["context"]
        self.assertTrue(source["pinned"])
        self.assertEqual(source["handoff"]["id"], "switch")
        self.assertEqual([e["message"] for e in source["dialogue"]], ["q1", "a1", "private", "q2", "a2", "q3"])
        self.assertIn("Choose the second", body)
        self.assertNotIn("omit ", body)
        self.assertEqual(result["work"][0]["thread"], self.child)
        self.assertIn("Executed.", body)
        log = run("git", "log", "-1", "--format=%B")
        self.assertNotIn("Choose the second", log)
        (repo / "note").write_text("different change")
        run("git", "add", "note")
        copied = run("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                     "commit-tree", run("git", "write-tree").strip(), "-m", log).strip()
        with self.assertRaises(subprocess.CalledProcessError) as exc:
            record("show", copied)
        self.assertIn("does not match Git", exc.exception.stderr)
        # Losing the live projection must neither change the archive nor
        # re-authorize the change when the native conversation moves on.
        (root / "t3").rename(root / "offline")
        with self.design.open("a") as f:
            f.write(row("event_msg", type="task_started", turn_id="third") + msg("user", "new", "Wait"))
        with self.assertRaises(subprocess.CalledProcessError):
            record("check", "HEAD")
        with self.assertRaises(subprocess.CalledProcessError) as exc:
            record("commit", "-m", "Use old approval", "--from", "second", "--reconciled", "new")
        self.assertIn("No completed fork", exc.exception.stderr)
        c.HOME.rename(root / "archived")
        self.assertEqual(record("show", "HEAD"), title + "\n" + body)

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


@unittest.skipUnless(os.getenv("WORKFLOWS_CHECK_502"), "local private T3 projection and archive required")
class LegacyHandoff(unittest.TestCase):
    def test_502_from_real_merge_read_only(self):
        # No fixture copy of private messages or IDs in Git. Resolve the
        # actual merge using the same reader as an ordinary inspection.
        def show(**env):
            command = [sys.executable, "-IB", c.__file__, "show", "7da2aa0"]
            output = subprocess.check_output(command, text=True, env=dict(os.environ, **env))
            title, body = output.split("\n", 1)
            self.assertTrue(title.startswith("c29c3f8"))
            return json.loads(body)

        change = show()
        source = change["design"]["context"]
        self.assertFalse(source["pinned"])
        self.assertEqual(source["window"], [1093, 1107])
        self.assertEqual(source["handoff"]["target"], source["run"])
        events = [e for e in source["dialogue"] if e["ordinal"] in (1105, 1106, 1107)]
        self.assertEqual([(e["provider"], e["role"]) for e in events],
                         [("piWorkflows", "user"), ("piWorkflows", "assistant")] * 2 + [("codex", "user")])
        self.assertTrue(all(e.get("text") for e in events))
        self.assertTrue("omittedModels" in events[1]["text"] and events[-1]["text"] == ".")
        jobs = [w for w in change["work"] if w.get("inherited")]
        self.assertEqual(len(jobs), 2)
        self.assertTrue(all(w["finished"] and w["events"][-1].get("text") for w in jobs))
        offline = show(T3CODE_HOME=os.devnull)
        self.assertIn("unavailable", offline["design"]["context"])


if __name__ == "__main__":
    unittest.main()
