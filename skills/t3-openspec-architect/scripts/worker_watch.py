"""What T3's record says each of a seat's workers is doing, and a notice when one has stopped."""
import argparse
from contextlib import closing, suppress
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading

HOOK_SECONDS = 4
HOOK_CHARS = 1500
RECENT_HOURS = 24   # a stop, a queued run or a quiet task older than this is history
QUEUED_MINUTES = 15
BEHIND = 20         # runs looked back through for the live one a queued message waits behind
QUIET_HOURS = 3
SILENT_MINUTES = 60
LATER_CHARS = 100   # of a re-used worker's present task, shown beside its thread's first name
OPEN = ("idle", "preparing", "queued", "starting", "running", "waiting")
LIVE = ("preparing", "starting", "running")
TOLD = ("failed", "cancelled", "interrupted")


def support():
    path = Path(__file__).with_name("workflow_support.py")
    spec = importlib.util.spec_from_file_location("workflow_support", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def t3_home():
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").resolve()


def moment(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def stamp(text):
    at = moment(text)
    return at.astimezone(timezone.utc).strftime("%-d %b %H:%M UTC" if os.name != "nt" else "%d %b %H:%M UTC")


def later_task(db, thread, child):
    """The opening words of the task a re-used worker thread is on now; None while it is on its first.

    A message sent to a finished worker starts a new task on the same thread, and the thread keeps
    the name of its first task. Shown alone, that name says the worker is doing work it has finished.
    """
    try:
        rows = db.execute("""
            SELECT json_extract(payload_json, '$.prompt') FROM orchestration_v2_projection_subagents
             WHERE thread_id=? AND child_thread_id=? ORDER BY started_at DESC LIMIT 2""", (thread, child)).fetchall()
    except sqlite3.Error:
        return None
    if len(rows) < 2 or not isinstance(rows[0][0], str) or not rows[0][0].strip():
        return None
    text = " ".join(rows[0][0].split())
    return text[:LATER_CHARS] + ("..." if len(text) > LATER_CHARS else "")


def workers(db, thread, now, hours):
    """Each worker this thread started lately or still has open, with its last run from the record."""
    since = (now - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    rows = db.execute("""
        SELECT child_thread_id, status, started_at, completed_at FROM orchestration_v2_projection_subagents
         WHERE thread_id=? AND child_thread_id IS NOT NULL AND (started_at >= ? OR status IN (?,?,?,?,?,?))
         ORDER BY started_at""", (thread, since, *OPEN)).fetchall()
    tasks = {}
    for child, status, started, completed in rows:
        tasks[child] = (status, started, completed)   # the latest task per worker wins
    found = []
    for child, (task, started, _) in tasks.items():
        runs = db.execute("""
            SELECT status, requested_at, completed_at FROM orchestration_v2_projection_runs
             WHERE thread_id=? ORDER BY ordinal DESC LIMIT ?""", (child, BEHIND)).fetchall()
        if not runs:
            continue
        # A message sent to a worker in the middle of a run queues behind that run. The worker is
        # doing the earlier one; what is queued is its next message, not work that never started.
        run = runs[0]
        if run[0] == "queued":
            run = next((earlier for earlier in runs[1:] if earlier[0] in LIVE), run)
        row = db.execute("SELECT title, updated_at FROM orchestration_v2_projection_threads WHERE thread_id=?",
                         (child,)).fetchone() or (None, None)
        last = run[2] or run[1]
        active = max(row[1] or last, last)   # the worker's thread is touched by everything it does
        title = " ".join((row[0] or child).split())
        later = later_task(db, thread, child)
        if later:
            title = f'{title} (the thread\'s first name; its latest task began: "{later}")'
        found.append({"thread": child, "title": title,
                      "task": task, "task_started": started, "run": run[0], "at": last, "active": active,
                      "trouble": trouble(task, run[0], moment(run[1]), moment(last), moment(active), now)})
    return found


def trouble(task, run, requested, last, active, now):
    """Why a worker needs a look, or None. Only what the record states; an interrupt is someone's choice."""
    # A task recorded as failed or cancelled was handed to the seat as that: it knows, and may
    # have put another worker on the job. The notice is for a stop the seat was not told of.
    if run == "failed" and task not in TOLD and (task in OPEN or now - last <= timedelta(hours=RECENT_HOURS)):
        return "stopped"
    # T3's record keeps a run queued for good even after its task is cancelled, so the seat
    # hears of one for a day and then it is history too; list still shows it.
    if run == "queued" and timedelta(minutes=QUEUED_MINUTES) <= now - requested <= timedelta(hours=RECENT_HOURS):
        return "queued"
    if run in LIVE and now - active >= timedelta(minutes=SILENT_MINUTES):
        return "silent"
    if task in OPEN and run not in LIVE and run not in ("failed", "queued") \
            and timedelta(hours=QUIET_HOURS) <= now - last <= timedelta(hours=RECENT_HOURS):
        return "quiet"
    return None


def notice(item):
    if item["trouble"] == "stopped":
        return (f"Worker stopped on an error, was handed back as finished and has not run since: {item['title']}, "
                f"{stamp(item['at'])}. Restart it or drop it.")
    if item["trouble"] == "queued":
        return (f"Worker's run was queued and never started: {item['title']}, queued {stamp(item['at'])}. "
                "Restart it or drop it.")
    if item["trouble"] == "silent":
        return (f"Worker's run is open but nothing has happened in it since {stamp(item['active'])}: "
                f"{item['title']}. Check it.")
    return (f"Worker has not run since {stamp(item['at'])} and has not handed back: {item['title']}. "
            "Check what it is waiting on.")


def notices(db, thread, now):
    lines = [notice(item) for item in workers(db, thread, now, RECENT_HOURS) if item["trouble"]]
    text = "\n".join(lines)
    if len(text) > HOOK_CHARS:
        kept = []
        for line in lines:
            if len("\n".join(kept + [line])) > HOOK_CHARS - 60:
                break
            kept.append(line)
        text = "\n".join(kept + [f"... and {len(lines) - len(kept)} more (worker_watch.py list)."])
    return text


def cmd_list(args, home):
    if not args.thread:
        raise ValueError("run inside a T3 thread or pass --thread (T3CODE_THREAD_ID is missing)")
    module = support()
    now = datetime.now(timezone.utc)
    with module.database(home) as db:
        found = workers(db, args.thread, now, args.hours)
    if not found:
        print(f"The record shows no worker of this thread in the last {args.hours} hours.")
    for item in sorted(found, key=lambda item: item["at"]):
        flag = {"stopped": "  <- stopped on an error, handed back as finished, not run since", "queued": "  <- queued, never started",
                "silent": "  <- run open, nothing happening", "quiet": "  <- no run for hours, not handed back",
                None: ""}[item["trouble"]]
        doing = f", last activity {stamp(item['active'])}" if item["run"] in LIVE else ""
        print(f"{item['title']}: last run {item['run']} {stamp(item['at'])}{doing}; task {item['task']}{flag}")


def cmd_hook(args, home):
    event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    name = event.get("hook_event_name")
    if name not in ("SessionStart", "UserPromptSubmit"):
        return
    module = support()
    config = module.registry(home)
    with module.database(home) as db:
        thread = module.resolve_thread(db, args.thread, event.get("session_id"))
        if not thread:
            return
        # Only a registered seat or an architect hears about its workers.
        known = thread in config.get("seats", {})
        if not known and config.get("architectProfile"):
            known = bool(module.architect_passages(home, db, thread, None, config["architectProfile"]))
        if not known:
            return
        text = notices(db, thread, datetime.now(timezone.utc))
    session = event.get("session_id") or thread
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None
    cache = home / "workflow-support" / "worker-watch.sqlite"
    if not text and not cache.exists():
        return
    # Say it once per change, and again whenever the session starts over (after a compaction too).
    with closing(sqlite3.connect(cache, timeout=2)) as seen, seen:
        seen.execute("PRAGMA synchronous=OFF")   # as for the passages' receipts: never wait on the disk
        seen.execute("CREATE TABLE IF NOT EXISTS told(session TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        seen.execute("BEGIN IMMEDIATE")
        row = seen.execute("SELECT digest FROM told WHERE session=?", (session,)).fetchone()
        if not text:
            seen.execute("DELETE FROM told WHERE session=?", (session,))
            return
        if name == "UserPromptSubmit" and row == (digest,):
            return
        seen.execute("INSERT OR REPLACE INTO told VALUES (?,?)", (session, digest))
    print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": text}}))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--thread", default=os.environ.get("T3CODE_THREAD_ID"))
    sub = parser.add_subparsers(dest="operation", required=True)
    p = sub.add_parser("list", parents=[common], help="each worker's last run and task state, from the record")
    p.add_argument("--hours", type=int, default=48, help="how far back to look (default 48)")
    sub.add_parser("hook", parents=[common], help="Claude Code hook: say when a worker has stopped")
    args = parser.parse_args()
    home = t3_home()
    if args.operation == "hook":
        # A hook must never break or stall a session: any failure or delay prints nothing.
        def run():
            with suppress(Exception):
                cmd_hook(args, home)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(HOOK_SECONDS)
        sys.stdout.flush()
        os._exit(0)
    cmd_list(args, home)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, LookupError) as error:
        sys.exit(f"Worker watch: {error}")
    except Exception as error:  # sqlite3.Error from the record
        sys.exit(f"Worker watch: {type(error).__name__}: {error}")
