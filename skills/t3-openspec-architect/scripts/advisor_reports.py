"""Private advisor case outbox. Only the receiving timer contacts T3 or SSH."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


BATCH = 16
CASE_ID = re.compile(r"advisor-[0-9a-f]{64}")
WINDOWS_EXCHANGE = (
    '& "$HOME/dev/venv/Scripts/python.exe" -I '
    '"$HOME/.t3/claude-architect/.claude/skills/t3-openspec-architect/scripts/advisor_reports.py" exchange'
)


def sibling(name):
    path = Path(__file__).with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def outbox(home):
    folder = home / "advisor-reports"
    # On Windows inherit the ordinary T3 user's ACL.
    folder.mkdir(mode=0o777 if os.name == "nt" else 0o700, exist_ok=True)
    db = sqlite3.connect(folder / "outbox.sqlite", timeout=5)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY, thread TEXT NOT NULL, topic TEXT NOT NULL,
            packet TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)""")
        return db
    except BaseException:
        db.close()
        raise


def limited(value, size):
    if not isinstance(value, str) or not value.strip() or len(value) > size or "\x00" in value:
        raise ValueError("invalid advisor report field")
    return value.strip()


def incident(topic):
    return " ".join(topic.casefold().split())


def identity(environment, thread, topic, occurrence=1):
    parts = [environment, thread, incident(topic)] + ([occurrence] if occurrence > 1 else [])
    return "advisor-" + hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def occurrence_of(packet):
    value = packet.get("occurrence", 1)
    if type(value) is not int or value < 1:
        raise ValueError("invalid advisor report occurrence")
    return value


def observe_goal(home, thread, goal):
    """Keep a short local history, including changes after the last reply."""
    with closing(outbox(home)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS goal_history (
                      thread TEXT PRIMARY KEY, observations TEXT NOT NULL)""")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT observations FROM goal_history WHERE thread=?", (thread,)).fetchone()
        history = json.loads(row[0]) if row else []
        if goal["status"] != "unknown" and (not history or history[-1]["goal"] != goal):
            history = history[-4:] + [{"observed": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                       "goal": goal}]
            db.execute("INSERT OR REPLACE INTO goal_history VALUES (?,?)", (thread,json.dumps(history)))
        return history[:-1] if history and history[-1]["goal"] == goal else history


def enqueue(home, thread, run, draft_path, topic, finding, *, advisor="Astra"):
    environment = (home / "userdata/environment-id").read_text(encoding="utf-8-sig").strip()
    topic = " ".join(limited(topic, 120).split())
    packet = dict(environment=limited(environment, 256), thread=limited(thread, 512), advisor=advisor,
                  run=limited(run, 512) if run is not None else None,
                  draft=limited(str(draft_path), 4096), topic=topic, finding=limited(finding, 4000))
    with closing(outbox(home)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # Reports of one incident collapse until it is delivered. The same name
        # after delivery is a new occurrence, and the inbox must receive it.
        handed = sum(1 for (name,) in db.execute(
            "SELECT topic FROM reports WHERE thread=? AND delivered=1", (packet["thread"],))
            if incident(name) == incident(topic))
        if handed:
            packet["occurrence"] = handed + 1
        key = identity(packet["environment"], packet["thread"], topic, handed + 1)
        db.execute("""INSERT INTO reports(id, thread, topic, packet) VALUES (?, ?, ?, ?)
                      ON CONFLICT(id) DO NOTHING""", (key, packet["thread"], topic, json.dumps(packet)))
    return key


def recent(home, thread):
    if not (home / "advisor-reports/outbox.sqlite").exists():
        return []
    with closing(outbox(home)) as db:
        topics = [topic for topic, in db.execute(
            "SELECT topic FROM reports WHERE thread=? ORDER BY rowid DESC LIMIT 24", (thread,))]
    latest = {}
    for topic in topics:
        latest.setdefault(incident(topic), topic)
    return list(latest.values())


def source_exchange(home, request):
    config = sibling("workflow_support").registry(home)
    if request["inbox"] != config["inbox"] or request["source"] != config["environmentId"]:
        raise ValueError("advisor report route differs from the source registry")
    ack = request["ack"]
    if not isinstance(ack, list) or len(ack) > BATCH or not all(CASE_ID.fullmatch(k) for k in ack):
        raise ValueError("invalid advisor report acknowledgement")
    if not ack:
        writer = sibling("astra_reply")
        writer.recover_findings(home)
        # Piggyback on the existing local drain. No model call, wake or goal mutation.
        try:
            threads = sibling("workflow_support").goal_observers(home, config)
        except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
            print(f"Goal observation unavailable: {exc}", file=sys.stderr)
            threads = []
        for thread in threads:
            try:
                reporter = writer.CaseReporter.for_parent(home, thread)
                if reporter and reporter.advice_only:
                    reporter.observe()
            except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
                print(f"Goal observation unavailable: {exc}", file=sys.stderr)
    with closing(outbox(home)) as db, db:
        db.executemany("UPDATE reports SET delivered=1 WHERE id=?", [(key,) for key in ack])
        rows = [] if ack else db.execute(
            "SELECT id, packet FROM reports WHERE delivered=0 ORDER BY rowid LIMIT ?", (BATCH,))
        return [{"id": key, **json.loads(packet)} for key, packet in rows]


def remote_exchange(host, request):
    # The stock Windows OpenSSH login shell is PowerShell. Its command is constant.
    # SSH destination and identity come only from the operator's unit environment.
    command = ["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=8",
               "-oStrictHostKeyChecking=yes", "--", host, WINDOWS_EXCHANGE]
    reply = subprocess.run(command, input=json.dumps(request).encode(), stdout=subprocess.PIPE,
                           check=True, timeout=60)
    return json.loads(reply.stdout)


def deliver(home, support, inbox, packet, source):
    key = packet["id"]
    thread = limited(packet["thread"], 512)
    topic = limited(packet["topic"], 120)
    occurrence = occurrence_of(packet)
    if packet["environment"] != source or identity(source, thread, topic, occurrence) != key:
        raise ValueError("advisor report identity differs from its source")
    if source == inbox["environmentId"] and thread == inbox["threadId"]:
        return  # A report about handling this inbox must never wake itself.
    advisor = packet.get("advisor", "Astra")
    if advisor not in ("Astra", "Fable", "Helper"):
        raise ValueError("unknown advisor")
    label = "Advisor helper" if advisor == "Helper" else f"{advisor} advisor"
    header = f"[workflow case] {label} {key}"
    report = (f"{header}\nReporter: {label} for thread {thread} in environment {source}"
              f"\nRun: {limited(packet['run'], 512) if packet['run'] is not None else 'unavailable'}"
              f"\nSource draft (on reporting host): {limited(packet['draft'], 4096)}"
              f"\nTopic: {topic}"
              + (f"\nOccurrence: {occurrence} (earlier reports under this topic were delivered)"
                 if occurrence > 1 else "")
              + f"\nFinding: {limited(packet['finding'], 4000)}")
    # A queued message is projected before the CLI acknowledges the send. Recover
    # the original delivery if this process or SSH died before the source got its ACK.
    with support.database(home) as db:
        if db.execute("""SELECT 1 FROM orchestration_v2_projection_messages
                          WHERE thread_id=? AND role='user'
                            AND json_extract(payload_json,'$.creationSource')='mcp'
                            AND json_extract(payload_json,'$.createdBy')='agent'
                            AND json_extract(payload_json,'$.senderThreadId') IS NULL
                            AND substr(json_extract(payload_json,'$.text'),1,?)=? LIMIT 1""",
                      (inbox["threadId"], len(header) + 1, header + "\n")).fetchone():
            return
    sent = subprocess.run(["t3", "thread", "send", "--base-dir", str(home), "--json",
                           inbox["threadId"], "-"], input=report.encode(), stdout=subprocess.PIPE,
                          check=True, timeout=90)
    receipt = json.loads(sent.stdout)
    if (receipt.get("threadId") != inbox["threadId"] or not receipt.get("messageId")
            or receipt.get("delivery") not in ("started", "queued")):
        raise ValueError("T3 did not acknowledge the advisor report in the registered inbox")


def drain(home, pull):
    import fcntl  # Only the receiving Linux host runs the timer.
    support = sibling("workflow_support")
    config = support.registry(home)
    inbox = config["inbox"]
    if inbox["environmentId"] != config["environmentId"]:
        raise ValueError("advisor drain belongs to the receiving environment")
    if pull:
        host = os.environ["ADVISOR_REPORTS_SSH_HOST"]
        source = os.environ["ADVISOR_REPORTS_SOURCE_ENVIRONMENT"]
        if source == config["environmentId"]:
            raise ValueError("advisor pull source must be a different environment")
        def exchange(request):
            return remote_exchange(host, request)
    else:
        source = config["environmentId"]
        def exchange(request):
            return source_exchange(home, request)

    # Never hold a source queue write lock during network I/O. Local and laptop
    # sources progress independently, including when the laptop is asleep.
    lane = "pull" if pull else "local"
    with (home / "workflow-support" / f"advisor-{lane}.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        request = {"inbox": inbox, "source": source, "ack": []}
        packets = exchange(request)
        if not isinstance(packets, list) or len(packets) > BATCH:
            raise ValueError("invalid advisor report batch")
        delivered = []
        try:
            for packet in packets:
                deliver(home, support, inbox, packet, source)
                delivered.append(packet["id"])
        finally:
            if delivered:
                exchange({**request, "ack": delivered})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["local", "pull", "exchange"])
    args = parser.parse_args()
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").resolve()
    if args.operation == "exchange":
        request = json.loads(sys.stdin.buffer.read(8192))
        print(json.dumps(source_exchange(home, request)))
    else:
        drain(home, args.operation == "pull")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, sqlite3.Error, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Advisor reports: {exc}")
