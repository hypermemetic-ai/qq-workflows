"""The owner's words come back whole, and open notes are stored only as slices of them."""
from contextlib import closing
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = (Path(__file__).resolve().parents[1] / "skills/t3-openspec-architect"
          / "scripts/owner_notes.py")

FIRST = ("Keep the collar high,  like the reference coat from the second board.\n"
         "The cuffs can stay as they are - I'll look again tomorrow.")
SECOND = "The jacket hem is too long; shorten it to the hip. Also, the collar: still too floppy."
THIRD = "Other thing: the buttons look fine."
FOURTH = "Yes, the collar is right now. Accept it."


class OwnerNotes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        (self.home / "userdata").mkdir()
        db = sqlite3.connect(self.home / "userdata/statev2.sqlite")
        db.executescript("""
            CREATE TABLE orchestration_v2_projection_runs (thread_id, run_id, ordinal, status);
            CREATE TABLE orchestration_v2_projection_messages
                (message_id, thread_id, created_at, role, payload_json);
            CREATE TABLE orchestration_v2_projection_turn_items
                (turn_item_id, thread_id, type, payload_json);
            CREATE TABLE orchestration_v2_projection_provider_threads
                (thread_id, payload_json, provider_thread_id, provider_instance_id);
        """)
        def put(key, at, text, thread="parent", source="mobile", author="user"):
            body = {"text": text, "creationSource": source, "createdBy": author}
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES(?,?,?,?,?)",
                       (key, thread, at, "user", json.dumps(body)))
        put("m1", "2026-12-08T09:00:00.000Z", FIRST)
        put("m2", "2026-12-08T10:30:00.000Z", SECOND, source="web")
        put("m3", "2026-12-08T10:30:05.000Z", THIRD)
        put("m4", "2026-12-08T12:00:00.000Z", FOURTH)
        put("w1", "2026-12-08T11:00:00.000Z", "the maker says the collar is done", source="mcp", author="agent")
        put("o1", "2026-12-08T11:30:00.000Z", "other parent collar", thread="other")
        db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('parent',?,'p','claude')",
                   (json.dumps({"nativeThreadRef": {"nativeId": "native-1", "strength": "strong"}}),))
        db.commit()
        db.close()
        (self.home / "userdata/environment-id").write_text("env-1")
        (self.home / "workflow-support").mkdir()
        (self.home / "workflow-support/registry.json").write_text(json.dumps(
            {"environmentId": "env-1", "seats": {"parent": []}}))

    def run_cli(self, *args, stdin=None, thread="parent", ok=True):
        env = {**os.environ, "T3CODE_HOME": str(self.home)}
        env.pop("T3CODE_THREAD_ID", None)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=stdin, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        if ok is not None:
            self.assertEqual(proc.returncode == 0, ok, proc.stderr + proc.stdout)
        return proc

    def store(self, subject="jacket"):
        return json.loads((self.home / "workflow-support/owner-notes" / f"{subject}.json").read_text("utf-8"))

    def add_collar(self):
        return self.run_cli("add", "--subject", "jacket", "--part", "collar", "--at", "2026-12-08T09",
                            "--from", "keep the COLLAR, high", "--to", "second   board!",
                            "--point-from", "collar", "--point-to", "high", "--reference", "reference coat")

    def test_words_prints_whole_owner_messages(self):
        out = self.run_cli("words").stdout
        for text in (FIRST, SECOND, THIRD, FOURTH):
            self.assertIn(text, out)
        self.assertNotIn("maker says", out)
        self.assertNotIn("other parent", out)
        self.assertLess(out.index(FIRST), out.index(FOURTH))
        self.assertIn("=== Owner, 2026-12-08T09:00:00.000Z ===", out)
        out = self.run_cli("words", "--grep", "COLLAR", "--grep", "floppy").stdout
        self.assertIn(SECOND, out)
        self.assertNotIn(FIRST, out)
        out = self.run_cli("words", "--since", "2026-12-08T10", "--until", "2026-12-08T10:30").stdout
        self.assertIn(SECOND, out)
        self.assertIn(THIRD, out)
        self.assertNotIn(FIRST, out)
        self.assertNotIn(FOURTH, out)
        out = self.run_cli("words", "--limit", "1").stdout
        self.assertIn("3 earlier matching messages not shown", out)
        self.assertIn(FOURTH, out)
        self.assertNotIn(THIRD, out)

    def test_add_stores_one_verbatim_slice(self):
        out = self.add_collar().stdout
        self.assertIn("Added note 1", out)
        note = self.store()["notes"][0]
        self.assertEqual(note["text"], "Keep the collar high,  like the reference coat from the second board")
        self.assertIn(note["text"], FIRST)
        self.assertEqual(note["point"], "collar high")
        self.assertEqual(set(note), {"id", "part", "thread", "message", "at", "text", "point", "reference",
                                     "about", "state", "closed_by", "answers"})
        self.assertEqual((note["thread"], note["message"], note["at"], note["state"], note["closed_by"],
                          note["answers"], note["reference"]),
                         ("parent", "m1", "2026-12-08T09:00:00.000Z", "open", None, [], "reference coat"))
        self.assertEqual(self.store()["subject"], "jacket")
        # Without --from/--to the whole message is the passage.
        self.run_cli("add", "--subject", "jacket", "--part", "hem", "--at", "2026-12-08T10:30:00")
        self.assertEqual(self.store()["notes"][1]["text"], SECOND)

    def test_add_refusals(self):
        args = ["add", "--subject", "jacket", "--part", "collar"]
        proc = self.run_cli(*args, "--at", "2027", ok=False)
        self.assertIn("0 owner messages", proc.stderr)
        proc = self.run_cli(*args, "--at", "2026-12-08T10:30", ok=False)
        self.assertIn("2026-12-08T10:30:00.000Z, 2026-12-08T10:30:05.000Z", proc.stderr)
        proc = self.run_cli(*args, "--at", "2026-12-08T09", "--from", "sleeves", "--to", "board", ok=False)
        self.assertIn("not in the owner's message", proc.stderr)
        proc = self.run_cli(*args, "--at", "2026-12-08T09", "--from", "eep the", "--to", "board", ok=False)
        self.assertIn("not in the owner's message", proc.stderr)
        proc = self.run_cli(*args, "--at", "2026-12-08T09", "--from", "cuffs", "--to", "collar", ok=False)
        self.assertIn("does not follow", proc.stderr)
        proc = self.run_cli("add", "--subject", "../x", "--part", "p", "--at", "2026-12-08T09", ok=False)
        self.assertIn("subject", proc.stderr)
        self.add_collar()
        proc = self.run_cli(
            "add", "--subject", "jacket", "--part", "other name", "--at", "2026-12-08T09",
            "--from", "keep the collar", "--to", "second board", ok=False)
        self.assertIn("already holds", proc.stderr)
        self.assertEqual(len(self.store()["notes"]), 1)
        self.assertEqual(sorted(p.name for p in (self.home / "workflow-support/owner-notes").iterdir()),
                         ["jacket.json", "lock"])

    def test_which_version_a_note_was_said_of(self):
        self.add_collar()
        self.assertIsNone(self.store()["notes"][0]["about"])
        self.assertIn("\nSaid of: not recorded\n", self.run_cli("brief", "--subject", "jacket").stdout)
        shown = self.run_cli("about", "1", "--subject", "jacket", "--text", " rough  3,  sent 09:00 ").stdout
        self.assertEqual(shown, "jacket note 1. Said of: rough 3, sent 09:00 "
                                "(taken from what was last shown to the owner)\n")
        self.assertEqual(self.store()["notes"][0]["about"], {"text": "rough 3, sent 09:00", "named": False})
        self.run_cli("add", "--subject", "jacket", "--part", "hem", "--at", "2026-12-08T10:30:00",
                     "--from", "jacket hem", "--to", "hip", "--about", "the shipped build", "--named")
        self.assertEqual(self.store()["notes"][1]["about"], {"text": "the shipped build", "named": True})
        brief = self.run_cli("brief", "--subject", "jacket").stdout
        self.assertIn("\nSaid of: rough 3, sent 09:00 (taken from what was last shown to the owner)\n", brief)
        self.assertIn("\nSaid of: the shipped build (the owner named it)\n", brief)
        for extra, said in ((["--text", " "], "one short line"), (["--text", "x" * 161], "one short line")):
            proc = self.run_cli("about", "1", "--subject", "jacket", *extra, ok=False)
            self.assertIn(said, proc.stderr)
        proc = self.run_cli("add", "--subject", "jacket", "--part", "hem", "--at", "2026-12-08T10:30:00",
                            "--from", "the collar", "--to", "floppy", "--named", ok=False)
        self.assertIn("--named goes with --about", proc.stderr)
        self.assertEqual(len(self.store()["notes"]), 2)
        spec = importlib.util.spec_from_file_location("owner_notes_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        notes = module.writer_notes(self.home, "parent")["notes"]
        self.assertEqual({n["id"]: n["said_of"] for n in notes},
                         {1: "rough 3, sent 09:00 (taken from what was last shown to the owner)",
                          2: "the shipped build (the owner named it)"})

    def test_answer_cut_from_the_review_file(self):
        self.add_collar()
        review = self.home / "REVIEW.md"
        body = "| 1 | RETURN | The collar is a thin strip set *onto* the neck;\nlower  doesn't change that. |\n| 2 | SHOW | ok |\n"
        review.write_bytes(body.encode("utf-8"))
        shown = self.run_cli("answer", "1", "--subject", "jacket", "--source", "review 13", "--file", str(review),
                             "--from", "return", "--to", "change that").stdout
        cut = "RETURN | The collar is a thin strip set *onto* the neck;\nlower  doesn't change that"
        self.assertIn(f"a cut of {review.resolve()}:\n{cut}\n", shown)
        answer = self.store()["notes"][0]["answers"][0]
        self.assertEqual((answer["source"], answer["text"], answer["file"]), ("review 13", cut, str(review.resolve())))
        self.assertEqual(answer["sha256"], hashlib.sha256(body.encode("utf-8")).hexdigest())
        self.assertIn("| answered: review 13\n", self.run_cli("list").stdout)

        for extra, said in ((["--from", "a thick band", "--to", "neck"], "is not in the file"),
                            (["--from", "ok", "--to", "return"], "does not follow"),
                            (["--from", "return"], "give --from and --to"),
                            (["--from", "return", "--to", "neck", "--text", "mine"], "no --text"),
                            ([], "give --from and --to")):
            proc = self.run_cli("answer", "1", "--subject", "jacket", "--source", "review 13", "--file", str(review),
                                *extra, ok=False)
            self.assertIn(said, proc.stderr)
        review.write_text("word " * 600, encoding="utf-8")
        proc = self.run_cli("answer", "1", "--subject", "jacket", "--source", "r", "--file", str(review),
                            "--from", "word", "--to", "word word word " * 150, ok=False)
        self.assertIn("cut at most 2000", proc.stderr)
        proc = self.run_cli("answer", "1", "--subject", "jacket", "--source", "r", "--from", "a", "--to", "b",
                            "--text", "mine", ok=False)
        self.assertIn("give --text, or --file", proc.stderr)
        proc = self.run_cli("answer", "1", "--subject", "jacket", "--source", "r", ok=False)
        self.assertIn("give --text, or --file", proc.stderr)
        self.assertEqual(len(self.store()["notes"][0]["answers"]), 1)

    def test_brief_answer_close(self):
        self.add_collar()
        self.run_cli("add", "--subject", "jacket", "--part", "collar", "--at", "2026-12-08T10:30:00",
                     "--from", "the collar", "--to", "floppy")
        self.run_cli("add", "--subject", "jacket", "--part", "hem", "--at", "2026-12-08T10:30:00",
                     "--from", "jacket hem", "--to", "hip", "--point-from", "shorten", "--point-to", "hip")
        brief = self.run_cli("brief", "--subject", "jacket").stdout
        self.assertTrue(brief.startswith("These are the owner's open notes, in the owner's own words"))
        self.assertNotIn("reviewer", brief.split("Part:")[0].lower())
        self.assertIn("Keep the collar high,  like the reference coat from the second board\n", brief)
        self.assertIn("\njacket hem is too long; shorten it to the hip\n", brief)
        self.assertIn("Reference the owner named: reference coat", brief)
        self.assertLess(brief.index("Part: collar"), brief.index("Part: hem"))
        only_hem = self.run_cli("brief", "--subject", "jacket", "--part", "hem").stdout
        self.assertNotIn("collar high", only_hem)

        self.run_cli("answer", "1", "--subject", "jacket", "--source", "review 12", "--text", "Collar still low.")
        answers = self.store()["notes"][0]["answers"]
        self.assertEqual([(a["source"], a["text"]) for a in answers], [("review 12", "Collar still low.")])
        self.assertTrue(answers[0]["at"].endswith("+00:00"))
        listed = self.run_cli("list").stdout
        self.assertIn("jacket #1 2026-12-08 09:00 [collar] open: collar high | answered: review 12 (seat's words)\n",
                      listed)
        self.assertIn("jacket #3 2026-12-08 10:30 [hem] open: shorten it to the hip", listed)

        proc = self.run_cli("close", "2", "--subject", "jacket", "--at", "2026-12-08T09", ok=False)
        self.assertIn("not later", proc.stderr)
        proc = self.run_cli("close", "2", "--subject", "jacket", "--at", "2026-12-08T10:30:00", ok=False)
        self.assertIn("not later", proc.stderr)
        self.run_cli("close", "2", "--subject", "jacket", "--at", "2026-12-08T12")
        note = self.store()["notes"][1]
        self.assertEqual(note["state"], "accepted")
        self.assertEqual(note["closed_by"], {"message": "m4", "at": "2026-12-08T12:00:00.000Z", "text": FOURTH})
        proc = self.run_cli("close", "2", "--subject", "jacket", "--at", "2026-12-08T12", "--replaced", ok=False)
        self.assertIn("already accepted", proc.stderr)
        self.run_cli("close", "3", "--subject", "jacket", "--at", "2026-12-08T12", "--replaced")
        self.assertEqual(self.store()["notes"][2]["state"], "replaced")
        brief = self.run_cli("brief", "--subject", "jacket").stdout
        self.assertNotIn("still too floppy", brief)
        self.assertNotIn("jacket hem", brief)
        self.assertNotIn("accepted", self.run_cli("list").stdout)
        self.assertIn("accepted", self.run_cli("list", "--all").stdout)

    def hook(self, source, thread="parent", session="none"):
        event = {"session_id": session, "hook_event_name": "SessionStart", "source": source}
        proc = self.run_cli("hook", stdin=json.dumps(event), thread=thread)
        return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"] if proc.stdout else ""

    def test_hook_after_compaction_only(self):
        text = self.hook("compact")
        self.assertEqual(text.splitlines(), [
            "This summary shortens the owner's words. Before briefing or judging from them, read them whole "
            "with owner_notes.py words."])
        self.add_collar()
        for source in ("startup", "resume", "clear"):
            self.assertEqual(self.hook(source), "")
        text = self.hook("compact", thread=None, session="native-1")
        self.assertIn("Open owner notes (whole text: owner_notes.py brief --subject S).", text)
        # The list is what a seat added by hand; the record is searched for anything else.
        self.assertIn("words --grep WORD", text)
        self.assertIn("Only the owner closes a note", text)
        self.assertIn("jacket #1 2026-12-08 09:00 [collar]: collar high", text)
        # A thread that is no registered seat and keeps no notes hears nothing.
        self.assertEqual(self.hook("compact", thread="other"), "")
        self.assertEqual(self.hook("compact", thread="worker-without-owner"), "")

    def test_enrolled_project_silences_hook_but_keeps_notes(self):
        self.add_collar()
        with closing(sqlite3.connect(self.home / "userdata/statev2.sqlite")) as db, db:
            db.execute("CREATE TABLE orchestration_v2_projection_threads(thread_id, project_id, deleted_at)")
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('parent','art',NULL)")
        route = self.home / "workflow-support/instructions.json"
        route.write_text(json.dumps(dict(version=1, projects={"art":{}}, rules=[], documents={})))
        self.assertEqual(self.hook("compact", thread=None, session="native-1"), "")
        self.assertIn("collar high", self.run_cli("list").stdout)
        route.unlink()
        self.assertIn("collar high", self.hook("compact"))

    def test_hook_caps_its_list(self):
        notes = [{"id": i, "part": "collar", "thread": "parent", "message": "m1",
                  "at": "2026-12-08T09:00:00.000Z", "text": f"note {i} " + "x" * 300, "point": None,
                  "reference": None, "state": "open", "closed_by": None, "answers": []} for i in range(1, 80)]
        folder = self.home / "workflow-support/owner-notes"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "jacket.json").write_text(json.dumps({"subject": "jacket", "notes": notes}))
        text = self.hook("compact")
        self.assertLessEqual(len(text), 3000)
        self.assertRegex(text.splitlines()[-1], r"^\.\.\. and \d+ more open notes")

    def test_hook_is_silent_on_a_broken_store(self):
        folder = self.home / "workflow-support/owner-notes"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "jacket.json").write_text("{not json")
        proc = self.run_cli("hook", stdin=json.dumps({"session_id": "", "source": "compact"}))
        self.assertEqual((proc.stdout, proc.returncode), ("", 0))
        proc = self.run_cli("hook", stdin="not json")
        self.assertEqual((proc.stdout, proc.returncode), ("", 0))
        (self.home / "userdata/statev2.sqlite").unlink()
        (folder / "jacket.json").unlink()
        proc = self.run_cli("hook", stdin=json.dumps({"session_id": "x", "source": "compact"}))
        self.assertEqual((proc.stdout, proc.returncode), ("", 0))


if __name__ == "__main__":
    unittest.main()
