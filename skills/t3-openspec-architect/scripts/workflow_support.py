"""Deliver registered project decisions and recover the private workflow case inbox."""
import argparse
import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys


def registry(home):
    path = home / "workflow-support/registry.json"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    data = json.loads(raw)
    actual = (home / "userdata/environment-id").read_text(encoding="utf-8-sig").strip()
    if data["environmentId"] != actual:
        raise ValueError("workflow registry belongs to another environment")
    return data


def database(home):
    uri = (home / "userdata/statev2.sqlite").resolve().as_uri() + "?mode=ro"
    return closing(sqlite3.connect(uri, uri=True, timeout=2))


def native_thread(db, session):
    rows = db.execute("""
        SELECT DISTINCT thread_id FROM orchestration_v2_projection_provider_threads
        WHERE json_extract(payload_json, '$.nativeThreadRef.nativeId') = ?
          AND json_extract(payload_json, '$.nativeThreadRef.strength') = 'strong'
        LIMIT 2""", (session,)).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def seat(db, thread, seats):
    seen = set()
    while thread and thread not in seen:
        if thread in seats:
            return thread
        seen.add(thread)
        row = db.execute("""
            SELECT json_extract(payload_json, '$.lineage.parentThreadId'),
                   json_extract(payload_json, '$.lineage.relationshipToParent')
            FROM orchestration_v2_projection_threads WHERE thread_id=? AND deleted_at IS NULL
            """, (thread,)).fetchone()
        if not row or row[1] != "subagent":
            return None
        thread = row[0]
    return None


def passage(source):
    path = Path(source["path"]).expanduser()
    if not path.is_absolute():
        raise ValueError(f"workflow source must be absolute: {path}")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for field in ("start", "end"):
        if not source.get(field, "").strip():
            raise ValueError(f"empty {field} anchor in {path}")
    starts = [i for i, s in enumerate(lines) if source["start"] in s]
    if len(starts) != 1:
        raise ValueError(f"expected one start anchor {source['start']!r} in {path}")
    first = starts[0]
    last = next((i for i in range(first, len(lines)) if source["end"] in lines[i]), None)
    if last is None:
        raise ValueError(f"missing end anchor {source['end']!r} after line {first+1} in {path}")
    return f"{source['scope']} ({path}, line {first+1})\n" + "\n".join(lines[first:last+1])


def cases(home, config, db):
    """The delivered T3 message is the durable case. Private dispositions refer to its ID."""
    inbox = config["inbox"]
    if inbox["environmentId"] != config["environmentId"]:
        raise ValueError("case inbox is on the configured receiving environment")
    return db.execute("""
        SELECT message_id, json_extract(payload_json,'$.text')
          FROM orchestration_v2_projection_messages WHERE thread_id=? AND role='user'
           AND (substr(json_extract(payload_json,'$.text'),1,15)='[workflow case]'
                OR message_id IN (SELECT value FROM json_each(?)))
         ORDER BY created_at, message_id""",
        (inbox["threadId"], json.dumps(config.get("existingCases", [])))).fetchall()


def dispositions(home):
    return sqlite3.connect(home / "workflow-support/cases.sqlite", timeout=5)


def inbox_rows(home, config, db):
    rows = cases(home, config, db)
    path = home / "workflow-support/cases.sqlite"
    closed = {}
    if path.exists():
        with closing(dispositions(home)) as journal:
            if journal.execute("SELECT 1 FROM sqlite_master WHERE name='dispositions'").fetchone():
                closed = dict(journal.execute("SELECT id, finding FROM dispositions"))
    return [(key, body, closed.get(key)) for key, body in rows]


def render(home, thread=None, session=None, inbox_summary=False, recipient=None):
    config = registry(home)
    if not config or not (thread or session):
        return ""
    with database(home) as db:
        if session:
            mapped = native_thread(db, session)
            if mapped and thread and mapped != thread:
                raise ValueError("hook thread and provider session identify different T3 threads")
            thread = mapped or thread
        bound = seat(db, thread, config["seats"])
        if not bound or (recipient and seat(db, recipient, config["seats"]) != bound):
            return ""
        parts = []
        for source in config["seats"][bound]:
            try:
                parts.append(passage(source))
            except (ValueError, OSError) as exc:
                parts.append(f"Standing decision unavailable for {source['scope']}. Recover the source before relying on this decision. {exc}")
        inbox = config["inbox"]
        if inbox_summary and thread == inbox["threadId"] and config["environmentId"] == inbox["environmentId"]:
            pending = [key for key, _, done in inbox_rows(home, config, db) if not done]
            if pending:
                parts.append(f"{len(pending)} open workflow case(s). Use workflow_support.py cases in this seat to recover the reports.")
        if sum(map(len, parts)) > 8000:
            raise ValueError(f"workflow disclosure for {bound} exceeds 8000 characters; narrow the registered passages")
        return "\n\n".join(parts)



def hook_context(home, thread, event):
    session = event["session_id"]
    text = render(home, thread, session, inbox_summary=True)
    if not session:
        return text
    cache = home / "workflow-support/delivered.sqlite"
    if not text and not cache.exists():
        return ""
    fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with closing(sqlite3.connect(cache, timeout=2)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS delivered(session TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT digest FROM delivered WHERE session=?", (session,)).fetchone()
        if not text:
            if row:
                db.execute("DELETE FROM delivered WHERE session=?", (session,))
                return "There are no current workflow passages for this session. Recheck scope before relying on an earlier passage."
            return ""
        if event["hook_event_name"] == "UserPromptSubmit" and row == (fingerprint,):
            return ""
        db.execute("INSERT OR REPLACE INTO delivered VALUES (?,?)", (session, fingerprint))
    return text

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("operation", choices=["hook", "context", "route", "cases", "close"])
    p.add_argument("--thread", default=os.getenv("T3CODE_THREAD_ID"))
    p.add_argument("--case")
    p.add_argument("--recipient", help="only disclose to a worker of the same seat")
    args = p.parse_args()
    home = Path(os.getenv("T3CODE_HOME") or Path.home() / ".t3")
    if args.operation == "hook":
        event = json.load(sys.stdin.buffer)
        # Native clients share provider processes. Never infer the seat from cwd.
        context = hook_context(home, args.thread, event)
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event["hook_event_name"],
                                                    "additionalContext": context}}))
    elif args.operation == "context":
        print(render(home, args.thread, recipient=args.recipient))
    else:
        config = registry(home)
        if not config:
            raise ValueError(f"workflow registry missing or empty: {home / 'workflow-support/registry.json'}")
        inbox = config["inbox"]
        if args.operation == "route":
            print(json.dumps(inbox))
            return
        if args.thread != inbox["threadId"]:
            raise ValueError("case review belongs to the receiving workflow seat")
        with database(home) as db:
            rows = inbox_rows(home, config, db)
        if args.operation == "cases":
            print(json.dumps([dict(id=k, report=v, disposition=d) for k, v, d in rows]))
            return
        finding = sys.stdin.buffer.read().decode("utf-8-sig").strip()
        if not finding or args.case not in {k for k, _, _ in rows}:
            raise ValueError("supply a delivered case ID and its evidenced disposition on stdin")
        with closing(dispositions(home)) as journal, journal:
            journal.execute("CREATE TABLE IF NOT EXISTS dispositions(id TEXT PRIMARY KEY, finding TEXT NOT NULL)")
            journal.execute("INSERT OR REPLACE INTO dispositions VALUES (?,?)", (args.case, finding))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        sys.exit(f"Workflow support: {exc}")
