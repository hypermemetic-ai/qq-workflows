#!/usr/bin/env python3
"""Resolve this T3 shell's role from the local T3 V2 read model and installation."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

USAGE = ("d04bfe16-7b54-4232-a754-b5b37af996ce", "mcp:818c1ace-aff5-47df-9117-f7f3c3720aef")


def timestamp(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("creation timestamp has no time zone")
    return instant


def installation_pending(private):
    # Defaults can already be visible while the installer verifies its write.
    # A first turn racing publication waits for that transaction's outcome.
    pending = private / "pending.json"
    if not pending.exists():
        return False
    if os.name == "nt":
        import msvcrt
        with (private / "install.lock").open("r+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_RLCK, 1)
            return pending.exists()
    import fcntl
    with (Path.home() / ".local/state/codex-route/lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        return pending.exists()


def resolve(home, thread):
    if not thread:
        return "ordinary: no T3 thread ID"
    private = home / "astra-planner"
    data = home / "userdata"
    env = (data / "environment-id").read_text(encoding="utf-8").strip()
    if (env, thread) == USAGE:
        return "ordinary: excluded usage thread"
    if installation_pending(private):
        return "ordinary: installation in progress"
    install = json.loads((private / "install.json").read_bytes())
    if not env or env != install["environmentId"] or (install["owner"], install["version"]) != ("t3-astra", 1):
        return "ordinary: environment mismatch"
    if install.get("ordinaryLeads") or install.get("plannerDefault", {}).get("instanceId") == "claudeAgent":
        return "ordinary: use gpt-6.3-astra on codex for new workers and reviewers"
    uri = (data / "statev2.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("""
            SELECT t.project_id, t.created_at, t.payload_json, e.sequence
            FROM orchestration_v2_projection_threads t
            JOIN orchestration_events e ON e.stream_id = t.thread_id
            WHERE t.thread_id = ? AND t.deleted_at IS NULL
              AND e.aggregate_kind = 'thread' AND e.application_event_version = 2
              AND e.event_type = 'thread.created' LIMIT 2
            """, (thread,)).fetchall()
    if len(rows) != 1:
        return "ordinary: missing or ambiguous creation identity"
    project, created, payload, sequence = rows[0]
    meta = json.loads(payload)
    if (meta["id"], meta["projectId"], meta["createdAt"]) != (thread, project, created):
        return "ordinary: thread metadata mismatch"
    released = isinstance(install["projects"], dict) and project in install["projects"] and project in install["scope"]
    everywhere = install.get("all")
    if not released:
        if not everywhere:
            return "ordinary: project outside the released scope"
        if not isinstance(everywhere["excluded"], list) or project in everywhere["excluded"]:
            return "ordinary: excluded project"
    selection = meta["modelSelection"]
    if (selection["instanceId"] not in install["instances"]
            or selection["instanceId"] not in ("codex", "codexComp")
            or selection["model"] != "gpt-6.3-astra"):
        return "ordinary: selected instance or model"
    lineage = meta["lineage"]
    if (lineage["parentThreadId"] is not None or lineage["relationshipToParent"] is not None
            or lineage["rootThreadId"] != thread or lineage.get("sideChat") or lineage.get("workflowStep")
            or meta.get("delegatedFrom") is not None):
        return "ordinary: child, fork or delegated thread"
    born = timestamp(created)
    boundary = install["boundary"] if released else everywhere["boundary"]
    cutoff = timestamp(boundary["at"])
    if type(sequence) is not int or type(boundary["sequence"]) is not int or boundary["sequence"] < 0:
        return "ordinary: unknown creation sequence"
    registry = json.loads((private / "migrations.json").read_bytes())[env]
    if not isinstance(registry, dict):
        raise ValueError("invalid migration registry")
    if thread in registry:
        state = registry[thread]
        if state == "live":
            return "planner live: explicit migration"
        if state == "rehearse":
            return "planner rehearse: fenced, reconstruct and draft only"
        return "ordinary: unmigrated or unknown migration state"
    if sequence <= boundary["sequence"] or born <= cutoff:
        return "ordinary: pre-cutover or tied creation"
    return "planner live: eligible post-cutover primary"


def main():
    try:
        home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
        print(resolve(home, os.environ.get("T3CODE_THREAD_ID")))
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        print(f"ordinary: role evidence unavailable ({type(error).__name__})")


if __name__ == "__main__":
    main()
