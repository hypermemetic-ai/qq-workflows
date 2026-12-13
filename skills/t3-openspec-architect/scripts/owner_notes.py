"""The owner's words from the T3 record, and one list per subject of the owner's open notes."""
import argparse
import contextlib
import hashlib
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import threading

SUBJECT = re.compile(r"[A-Za-z0-9_-]{1,64}")
CLOSING_CHARS = 2000
ANSWER_CHARS = 2000
HOOK_CHARS = 3000
ADVISOR_NOTE_CHARS = 300
ADVISOR_FIELD_CHARS = 6000
HOOK_SECONDS = 4

COMPACT_LINE = ("This summary shortens the owner's words. Before briefing or judging from them, "
                "read them whole with owner_notes.py words (beside astra_reply.py).")
OPEN_LINE = ("Open owner notes (whole text: owner_notes.py brief --subject S). "
             "For earlier decisions search words --grep WORD. Only the owner closes a note.")
BRIEF_LINE = "These are the owner's open notes, in the owner's own words from the T3 record."

_modules = {}


def sibling(name):
    # Loaded on first use, so astra_reply can load this file without a cycle.
    if name not in _modules:
        path = Path(__file__).with_name(name + ".py")
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _modules[name] = module
    return _modules[name]


def t3_home():
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").resolve()


def folder(home):
    return home / "workflow-support" / "owner-notes"


def owner_messages(home, thread):
    """Owner messages exactly as the advisor sees them."""
    return sibling("astra_reply").conversation(home, thread)["messages"]


def store_path(home, subject):
    if not SUBJECT.fullmatch(subject or ""):
        raise ValueError("a subject is 1-64 letters, digits, '-' or '_'")
    return folder(home) / (subject + ".json")


def load(home, subject):
    path = store_path(home, subject)
    if not path.exists():
        return {"subject": subject, "notes": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("subject") != subject or not isinstance(data.get("notes"), list):
        raise ValueError(f"unreadable owner notes: {path}")
    return data


def subjects(home):
    names = sorted(p.stem for p in folder(home).glob("*.json") if SUBJECT.fullmatch(p.stem))
    return [load(home, name) for name in names]


@contextlib.contextmanager
def exclusive(home):
    # The same OS lock as astra_reply, but waiting: two quick edits should both land.
    path = folder(home)
    path.mkdir(parents=True, exist_ok=True)
    with (path / "lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(home, data):
    path = store_path(home, data["subject"])
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temp.replace(path)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def when(at):
    return (at or "")[:16].replace("T", " ")


def line(text, limit):
    flat = " ".join(text.split())
    # Marked as cut in words, so a shortened line is never mistaken for a quote with an ellipsis.
    return flat if len(flat) <= limit else flat[:limit] + " (cut)"


def said_of(text, named):
    """Which version a note was said of, and whether the owner named it or it is taken from what was shown."""
    text = " ".join((text or "").split())
    if not text or len(text) > 160:
        raise ValueError("--about names the version on one short line")
    return {"text": text, "named": bool(named)}


def about_line(note):
    about = note.get("about")
    if not about:
        return "Said of: not recorded"
    how = "the owner named it" if about["named"] else "taken from what was last shown to the owner"
    return f"Said of: {about['text']} ({how})"


def one_message(messages, prefix):
    if not prefix:
        raise ValueError("--at needs a timestamp prefix")
    found = [m for m in messages if m["at"].startswith(prefix)]
    if len(found) != 1:
        stamps = ", ".join(m["at"] for m in found) or "none"
        raise ValueError(f"{len(found)} owner messages match --at {prefix!r} (candidates: {stamps})")
    return found[0]


def normalized(text):
    """Letters and digits only, case-folded, with each character's place in the original."""
    chars, places = [], []
    for i, ch in enumerate(text):
        if ch.isalnum():
            for c in ch.casefold():
                chars.append(c)
                places.append(i)
    return "".join(chars), places


def occurrences(text, norm, places, words):
    """Whole-word matches of the words, as (start, end) in the original text and in norm."""
    needle = "".join(c.casefold() for c in words if c.isalnum())
    if not needle:
        raise ValueError(f"{words!r} has no letters or digits")
    at = norm.find(needle)
    while at >= 0:
        start, end = places[at], places[at + len(needle) - 1] + 1
        before = start == 0 or not text[start - 1].isalnum()
        after = end == len(text) or not text[end].isalnum()
        if before and after:
            yield at, at + len(needle), start, end
        at = norm.find(needle, at + 1)


def passage(text, first, last, what="passage", where="the owner's message"):
    """One contiguous slice of text: from the first words through the last, both whole."""
    if first is None and last is None:
        return text
    if not first or not last:
        raise ValueError(f"give both ends of the {what}")
    norm, places = normalized(text)
    begin = next(occurrences(text, norm, places, first), None)
    if begin is None:
        raise ValueError(f"the {what} start {first!r} is not in {where}")
    for at, stop, _, end in occurrences(text, norm, places, last):
        if at >= begin[0] and stop >= begin[1]:
            return text[begin[2]:end]
    raise ValueError(f"the {what} end {last!r} does not follow {first!r} in {where}")


def cmd_words(args, home):
    messages = owner_messages(home, args.thread)
    wanted = [w.casefold() for w in args.grep]
    chosen = [m for m in messages
              if (not args.since or m["at"] >= args.since)
              and (not args.until or m["at"][:len(args.until)] <= args.until)
              and all(w in m["text"].casefold() for w in wanted)]
    shown = chosen[-args.limit:]
    if len(chosen) > len(shown):
        print(f"({len(chosen) - len(shown)} earlier matching messages not shown; use --since or --limit.)\n")
    if not shown:
        print("No owner messages match.")
    for m in shown:
        print(f"=== Owner, {m['at']} ===")
        print(m["text"])
        print()


def cmd_add(args, home):
    part = " ".join((args.part or "").split())
    if not part or len(part) > 80:
        raise ValueError("--part is a short name on one line")
    message = one_message(owner_messages(home, args.thread), args.at)
    text = passage(message["text"], args.from_words, args.to_words)
    point = None
    if args.point_from is not None or args.point_to is not None:
        point = passage(text, args.point_from, args.point_to, "point")
    reference = " ".join(args.reference.split()) if args.reference else None
    about = said_of(args.about, args.named) if args.about else None
    if args.named and not about:
        raise ValueError("--named goes with --about")
    with exclusive(home):
        data = load(home, args.subject)
        for note in data["notes"]:
            if note["message"] == message["id"] and note["text"] == text:
                raise ValueError(f"note {note['id']} already holds this passage")
        note = {"id": max((n["id"] for n in data["notes"]), default=0) + 1, "part": part,
                "thread": args.thread, "message": message["id"], "at": message["at"], "text": text,
                "point": point, "reference": reference, "about": about, "state": "open", "closed_by": None,
                "answers": []}
        data["notes"].append(note)
        save(home, data)
    print(f"Added note {note['id']} to {args.subject}, part {part}, owner {message['at']}:")
    print(text)


def cmd_list(args, home):
    if args.subject:
        groups = [load(home, args.subject)]
    else:
        groups = [d for d in subjects(home) if any(n["thread"] == args.thread for n in d["notes"])]
    shown = 0
    for data in groups:
        for n in data["notes"]:
            if (args.all or n["state"] == "open") and (not args.part or n["part"] == args.part):
                latest = ""
                if n["answers"]:
                    last = n["answers"][-1]
                    latest = f" | answered: {last['source']}" + ("" if last.get("file") else " (seat's words)")
                print(f"{data['subject']} #{n['id']} {when(n['at'])} [{n['part']}] {n['state']}: "
                      f"{line(n['point'] or n['text'], 80)}{latest}")
                shown += 1
    if not shown:
        print("No owner notes match.")


def cmd_brief(args, home):
    data = load(home, args.subject)
    notes = [n for n in data["notes"] if n["state"] == "open" and (not args.part or n["part"] in args.part)]
    if not notes:
        print(f"No open owner notes on {args.subject}.")
        return
    print(BRIEF_LINE)
    parts = list(dict.fromkeys(n["part"] for n in notes))
    for part in parts:
        print(f"\nPart: {part}")
        for n in notes:
            if n["part"] != part:
                continue
            print(f"\nNote {n['id']}, owner, {when(n['at'])}:")
            print(n["text"])
            if n["reference"]:
                print(f"Reference the owner named: {n['reference']}")
            print(about_line(n))


def find(data, ident):
    for note in data["notes"]:
        if note["id"] == ident:
            return note
    raise ValueError(f"no note {ident} in {data['subject']}")


def cmd_answer(args, home):
    source = args.source.strip()
    if not source:
        raise ValueError("--source must say something")
    answer = {"at": now(), "source": source}
    if args.file:
        # A cut of the review's own file, so the answer is the reviewer's wording and can be found again.
        if args.text is not None or not args.from_words or not args.to_words:
            raise ValueError("with --file give --from and --to, and no --text")
        path = Path(args.file).expanduser().resolve()
        raw = path.read_bytes()
        text = passage(raw.decode("utf-8"), args.from_words, args.to_words, "answer", "the file")
        if len(text) > ANSWER_CHARS:
            raise ValueError(f"the answer is {len(text)} characters; cut at most {ANSWER_CHARS}")
        answer.update(text=text, file=str(path), sha256=hashlib.sha256(raw).hexdigest())
    else:
        if args.from_words or args.to_words or not (args.text or "").strip():
            raise ValueError("give --text, or --file with --from and --to")
        answer["text"] = args.text.strip()
    with exclusive(home):
        data = load(home, args.subject)
        find(data, args.id)["answers"].append(answer)
        save(home, data)
    kind = f"a cut of {answer['file']}" if args.file else "in your words, not a reviewer's"
    print(f"Recorded {source!r} against {args.subject} note {args.id}, {kind}:")
    print(answer["text"])


def cmd_about(args, home):
    about = said_of(args.text, args.named)
    with exclusive(home):
        data = load(home, args.subject)
        note = find(data, args.id)
        note["about"] = about
        save(home, data)
    print(f"{args.subject} note {args.id}. {about_line(note)}")


def cmd_close(args, home):
    with exclusive(home):
        data = load(home, args.subject)
        note = find(data, args.id)
        if note["state"] != "open":
            raise ValueError(f"note {args.id} is already {note['state']}")
        messages = owner_messages(home, note["thread"])
        message = one_message(messages, args.at)
        order = [m["id"] for m in messages]
        later = (order.index(message["id"]) > order.index(note["message"])
                 if note["message"] in order else message["at"] > note["at"])
        if not later:
            raise ValueError(f"the owner message at {message['at']} is not later than the note's ({note['at']})")
        note["state"] = "replaced" if args.replaced else "accepted"
        note["closed_by"] = {"message": message["id"], "at": message["at"], "text": message["text"][:CLOSING_CHARS]}
        save(home, data)
    print(f"Closed {args.subject} note {args.id} as {note['state']} on the owner's message at {message['at']}.")


def open_notes(home, thread):
    """Open notes from this thread in every subject, oldest first."""
    found, any_notes = [], False
    for data in subjects(home):
        for n in data["notes"]:
            if n["thread"] == thread:
                any_notes = True
                if n["state"] == "open":
                    found.append((data["subject"], n))
    found.sort(key=lambda item: (item[1]["at"], item[0], item[1]["id"]))
    return found, any_notes


def hook_text(home, thread):
    if not thread or not owner_messages(home, thread):
        return ""
    lines = [COMPACT_LINE]
    found, _ = open_notes(home, thread)
    if found:
        lines.append(OPEN_LINE)
        for index, (subject, n) in enumerate(found):
            entry = f"{subject} #{n['id']} {when(n['at'])} [{n['part']}]: {line(n['point'] or n['text'], 100)}"
            rest = len(found) - index
            tail = f"... and {rest} more open notes (owner_notes.py list)."
            if len("\n".join(lines + [entry])) + (len(tail) + 1 if rest > 1 else 0) > HOOK_CHARS:
                lines.append(tail)
                break
            lines.append(entry)
    return "\n".join(lines)


def cmd_hook(args, home):
    event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    if event.get("source") != "compact":
        return
    support = sibling("workflow_support")
    config = support.registry(home)
    with support.database(home) as db:
        thread = support.resolve_thread(db, args.thread, event.get("session_id"))
        # Only a registered seat, an architect, or a thread that already keeps notes hears about this.
        known = thread in config.get("seats", {}) or open_notes(home, thread)[1]
        if not known and config.get("architectProfile"):
            known = bool(support.architect_passages(home, db, thread, None, config["architectProfile"]))
    if not known:
        return
    text = hook_text(home, thread)
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name", "SessionStart"),
                                                "additionalContext": text}}))


def advisor_notes(home, thread, *, finish=False):
    """Budget the latest remarks first. At completion cover distinct concerns before repeats."""
    found, any_notes = open_notes(home, thread)
    if not any_notes:
        return None
    found.reverse()
    if finish:
        # A string of sleeve revisions can displace every earlier note on the
        # pose. Keep recency within each round across subjects and parts.
        depth, rounds = {}, {}
        for subject, note in found:
            key = subject, note["part"]
            depth[key] = depth.get(key, 0) + 1
            rounds.setdefault(depth[key], []).append((subject, note))
        found = [entry for group in rounds.values() for entry in group]
    items, used = [], 2
    for subject, n in found:
        text = (n.get("point") if finish else None) or n["text"]
        item = {"subject": subject, "id": n["id"], "at": n["at"], "part": n["part"], "state": "open",
                "text": text[:ADVISOR_NOTE_CHARS], "said_of": about_line(n)[len("Said of: "):]}
        size = len(json.dumps(item, ensure_ascii=False)) + 2
        if used + size > ADVISOR_FIELD_CHARS:
            break
        items.append(item)
        used += size
    return {"notes": items, "left_out": len(found) - len(items)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--thread", default=os.environ.get("T3CODE_THREAD_ID"))
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)

    p = sub.add_parser("words", parents=[common], help="the owner's messages in this thread, whole")
    p.add_argument("--since", help="ISO time; messages at or after it")
    p.add_argument("--until", help="ISO time or prefix; messages up to and including it")
    p.add_argument("--grep", action="append", default=[], help="a word every message shown must contain")
    p.add_argument("--limit", type=int, default=30, help="newest matching messages to show (default 30)")

    p = sub.add_parser("add", parents=[common], help="store a verbatim passage of one owner message")
    p.add_argument("--subject", required=True)
    p.add_argument("--part", required=True)
    p.add_argument("--at", required=True, help="timestamp prefix of the owner message")
    p.add_argument("--from", dest="from_words", help="first words of the passage")
    p.add_argument("--to", dest="to_words", help="last words of the passage")
    p.add_argument("--point-from")
    p.add_argument("--point-to")
    p.add_argument("--reference", help="what the owner named as the reference")
    p.add_argument("--about", help="the version the owner said it of, e.g. the build last shown to them")
    p.add_argument("--named", action="store_true", help="the owner named that version themselves")

    p = sub.add_parser("list", parents=[common], help="one line per note a seat added; for all the owner said, use words --grep")
    p.add_argument("--subject")
    p.add_argument("--part")
    p.add_argument("--all", action="store_true", help="include closed notes")

    p = sub.add_parser("brief", parents=[common], help="open notes, whole, for a worker or reviewer brief")
    p.add_argument("--subject", required=True)
    p.add_argument("--part", action="append")

    p = sub.add_parser("answer", parents=[common], help="record what a review or check said to a note")
    p.add_argument("id", type=int)
    p.add_argument("--subject", required=True)
    p.add_argument("--source", required=True, help="which review or check, e.g. 'review 12'")
    p.add_argument("--file", help="the review's own file; the answer is a cut of it")
    p.add_argument("--from", dest="from_words", help="first words of the cut")
    p.add_argument("--to", dest="to_words", help="last words of the cut")
    p.add_argument("--text", help="only for an answer that is in no file; stored as the seat's own words")

    p = sub.add_parser("about", parents=[common], help="record which version a note was said of")
    p.add_argument("id", type=int)
    p.add_argument("--subject", required=True)
    p.add_argument("--text", required=True, help="the version, e.g. the build last shown to the owner")
    p.add_argument("--named", action="store_true", help="the owner named that version themselves")

    p = sub.add_parser("close", parents=[common], help="close a note on a later owner message")
    p.add_argument("id", type=int)
    p.add_argument("--subject", required=True)
    p.add_argument("--at", required=True, help="timestamp prefix of the owner's closing message")
    p.add_argument("--replaced", action="store_true")

    sub.add_parser("hook", parents=[common], help="Claude Code SessionStart hook after compaction")
    args = parser.parse_args()
    home = t3_home()

    if args.operation == "hook":
        # A hook must never break or stall a session: any failure or delay prints nothing.
        def run():
            with contextlib.suppress(Exception):
                cmd_hook(args, home)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(HOOK_SECONDS)
        sys.stdout.flush()
        os._exit(0)

    if args.operation in ("words", "add") and not args.thread:
        parser.error("run inside a T3 thread or pass --thread (T3CODE_THREAD_ID is missing)")
    if args.operation == "words" and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.operation == "list" and not args.subject and not args.thread:
        parser.error("pass --subject, or run inside a T3 thread")
    commands = {"words": cmd_words, "add": cmd_add, "list": cmd_list, "brief": cmd_brief,
                "answer": cmd_answer, "about": cmd_about, "close": cmd_close}
    commands[args.operation](args, home)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, LookupError) as error:
        sys.exit(f"Owner notes: {error}")
    except Exception as error:  # sqlite3.Error from the record
        sys.exit(f"Owner notes: {type(error).__name__}: {error}")
