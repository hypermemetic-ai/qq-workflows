"""Keep a private, immutable transcript index. The commit subject is the title.

Run commit -m 'Describe the change' with staged paths. Use show HEAD to reopen.
Only visible dialogue is copied. Tool activity and encrypted messages are pointers.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from uuid import UUID


TRAILER = "Workflow-Record"
HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
STORE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "qq-workflows/records"
SENSITIVE = re.compile(
    r"(?i)-----BEGIN .*PRIVATE KEY|\b(?:authorization|bearer)\s*[: ]|://[^/\s]+:[^/\s]+@|"
    r"(?:api[_ -]?key|access[_ -]?key|secret|password|passwd|token|credential)\s*[\"']?\s*[:=]|"
    r"\b(?:sk-|gh[porsu]_|github_pat_|AKIA)[\w-]{12,}|(?-i:\b[A-Z][A-Z0-9_]{2,}=)"
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def visible(text):
    # Never archive a provider's inline handoff prompt: it can contain nested
    # commands, tool results and private context. Read the original dialogue.
    if (text and "Context handoff (" not in text and not SENSITIVE.search(text)
            and not text.lstrip().startswith(("Delegated task node:", "[T3 Code:"))):
        return {"text": text}
    return {"omitted": "restricted or non-text"}


def locate(thread):
    thread = str(UUID(thread))
    files = [*HOME.glob(f"sessions/*/*/*/rollout-*-{thread}.jsonl"),
             *HOME.glob(f"archived_sessions/rollout-*-{thread}.jsonl")]
    require(len(files) == 1, "Expected one local Codex session for " + thread)
    return files[0]


def metadata(path):
    with path.open("rb") as f:
        row = json.loads(f.readline())
    require(row["type"] == "session_meta", "Missing native session header")
    return row["payload"]


def design_lines(path, first):
    # A long-lived session may be gigabytes. Locate the first selected turn
    # backwards, then read only its suffix. Ignore model compaction summaries.
    with path.open("rb") as f:
        end = f.seek(0, 2)
        pos = end
        suffix = b""
        while pos:
            length = min(pos, 1024 * 1024)
            pos -= length
            f.seek(pos)
            block = f.read(length) + suffix
            start = len(block)
            while start:
                offset = block.rfind(b"\n", 0, start - 1) + 1
                if not offset and pos:
                    break
                if b'"task_started"' in block[offset:min(start, offset+160)]:
                    p = json.loads(block[offset:start])["payload"]
                    if p.get("type") == "task_started" and (not first or p["turn_id"] == first):
                        f.seek(pos + offset)
                        while f.tell() < end:
                            yield f.readline(end - f.tell())
                        return
                start = offset
            suffix = block[:start]
    raise ValueError("No matching design turn")


def section(thread, lines, child=False):
    events, turns, tasks = [], {}, {}
    turn = done = None
    for line in lines:
        row = json.loads(line)
        p = row["payload"]
        kind = p.get("type")
        if row["type"] == "event_msg":
            if kind == "task_started":
                turn = p["turn_id"]
                turns[turn] = dict(start=row["timestamp"], root=p.get("root_turn_id", turn))
            elif kind == "task_complete":
                done = p["turn_id"]
            continue
        if not turn or row["type"] != "response_item":
            continue
        entry = dict(turn=turn, time=row["timestamp"], item=p.get("id"))
        if kind == "message":
            role = p["role"]
            if role == "user":
                meta = p.get("internal_chat_message_metadata_passthrough") or {}
                kinds = meta.get("content_item_kinds") or []
                if not any(k.startswith("user.") for k in kinds):
                    continue
            elif role != "assistant" or p.get("phase") not in ("commentary", "final_answer"):
                continue
            text = "".join(v["text"] for v in p["content"] if v["type"] in ("input_text", "output_text"))
            if role == "user" and text.startswith(("[T3 Code:", "Delegated task node:",
                                                   "<environment_context>", "# AGENTS.md instructions")):
                continue
            entry["role"] = p.get("phase") or role
            entry.update(visible(text))
        elif kind == "agent_message":
            entry.update(role="agent", omitted="private exchange")
        elif kind in ("function_call", "custom_tool_call", "web_search_call"):
            entry.update(role="tool", tool=p.get("name") or kind)
            if not child and p.get("name") == "spawn_agent":
                tasks[p["call_id"]] = entry
                entry["launch"] = None
        elif kind == "function_call_output" and p.get("call_id") in tasks:
            try:
                name = json.loads(p["output"]).get("task_name")
                if name and re.fullmatch("/root/[a-z0-9_]+", name):
                    tasks[p["call_id"]]["launch"] = name
            except (ValueError, AttributeError):
                pass  # An unresolved launch requires an explicit --work.
            continue
        else:
            continue
        require(entry["item"], "Missing native item ID")
        events.append(entry)
    require(events, "Empty transcript section")
    return dict(thread=thread, turns=turns, events=events, finished=done == turn)


def design(thread, first):
    path = locate(thread)
    meta = metadata(path)
    require(meta["id"] == thread and not meta.get("parent_thread_id"), "Expected a main session")
    result = section(thread, design_lines(path, first))
    require(any(e["role"] == "user" for e in result["events"]), "No owner message in range")
    return result


def find_child(name, parent):
    if not name.startswith("/root/"):
        return locate(name)
    # Native spawn results may identify a child only by its path.
    starts = [datetime.fromisoformat(t["start"]).astimezone() for t in parent["turns"].values()]
    dates = set()
    for start in starts:
        dates.update((start + timedelta(days=i)).strftime("%Y/%m/%d") for i in (0, 1))
    matches = []
    for date in dates:
        for path in (HOME / "sessions" / date).glob("rollout-*.jsonl"):
            try:
                m = metadata(path)
            except (OSError, ValueError):
                continue
            if m.get("parent_thread_id") == parent["thread"] and m.get("agent_path") == name:
                matches.append(path)
    require(len(matches) == 1, "Ambiguous or absent child. Supply --work with its UUID")
    return matches[0]


def work(name, parent, partial):
    path = find_child(name, parent)
    meta = metadata(path)
    require(meta.get("parent_thread_id") == parent["thread"], "Unrelated work session")
    require(path.name.endswith("-" + meta["id"] + ".jsonl"), "Work session identity mismatch")
    with path.open("rb") as f:
        # Inherited context can include copies of earlier tasks and even a
        # second session header. Never archive that prefix as child work.
        owner_items = {e["item"] for e in parent["events"] if e["role"] == "user"}
        inherited = []
        for _ in range(meta.get("subagent_history_start_ordinal") or 1):
            row = json.loads(next(f))
            if row["type"] == "response_item" and row["payload"].get("id") in owner_items:
                inherited.append(row["payload"]["id"])
        result = section(meta["id"], f, child=True)
    require(next(iter(result["turns"].values()))["root"] in parent["turns"], "Work outside design range")
    final = any(e["role"] == "final_answer" and e["turn"] == next(reversed(result["turns"]))
                for e in result["events"])
    require(partial or (result["finished"] and final), "Unfinished work. Wait for the result")
    result["path"] = meta["agent_path"]
    result["inherited"] = inherited
    result["started"] = meta["timestamp"]
    return result


def capture(thread, first=None, children=None, partial=False, reconciled=None):
    meta = metadata(locate(thread))
    owner = meta.get("parent_thread_id") or thread
    if owner != thread:
        require(partial and not children, "A child can only record itself with --partial")
        children = [thread]
    parent = design(owner, first)
    events = parent["events"]
    selected = children or [e["launch"] for e in events if "launch" in e]
    require(all(selected), "Unresolved launch. Specify --work explicitly")
    jobs = [work(name, parent, partial) for name in selected]
    require(len({j["thread"] for j in jobs}) == len(jobs), "Duplicate work section")
    user = next(e for e in reversed(events) if e["role"] == "user")
    if reconciled:
        require(reconciled == user["item"], "Reconciliation is out of date")
        parent["reconciled"] = reconciled
    else:
        # Check order at dispatch, not just the child's first turn. Corrections
        # can arrive during launch and within a single turn.
        for job in jobs:
            launches = [e for e in events if e.get("launch") == job["path"]]
            require(datetime.fromisoformat(user["time"]) < datetime.fromisoformat(job["started"])
                    and all(events.index(e) > events.index(user) for e in launches),
                    "Newer owner input. Review and reconcile, then use --reconciled " + user["item"])
    require(design(owner, first)["events"] == events, "Parent changed while recording. Review the new input")
    tools = [e for e in events if e["role"] == "tool"]
    parent["events"] = [e for e in events if e["role"] != "tool"]
    if tools:
        jobs.append(dict(parent, events=tools))
    require(jobs, "No execution found")
    return dict(version=1, partial=partial, design=parent, work=jobs)


# Historical names are valid only in matching call/result pairs. Keep the
# original names and hashes intact, including across an in-flight upgrade.
PI_DISPATCH = {"execute", "execute_outcome", "report_issue"}
PI_MANAGE = {"manage_execution", "control_outcome"}
PI_CONTROLS = PI_DISPATCH | PI_MANAGE


def pi_payload(content):
    body = [{"type": "text", "text": content}] if isinstance(content, str) else content
    return sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def pi_assignment(call):
    args = call["arguments"]
    if call["name"] == "report_issue":
        return args.get("issue")
    if "outcome" in args:  # Historical private brief; never prepend the old display copy.
        return args["outcome"]
    task, limits = args.get("task"), args.get("constraints")
    return f"{task}\n\nConstraints: {limits}" if limits else task


def pi_branch(path):
    """Resolve Pi's active JSONL branch. Drop tool bodies, thoughts and images while indexing."""
    require(path.is_absolute() and path.resolve() == path and path.suffix == ".jsonl",
            "Expected a local absolute Pi transcript path")
    rows, digest = {}, sha256()
    with path.open("rb") as stream:
        first = next(stream)
        digest.update(first)
        header = json.loads(first)
        require(header["type"] == "session" and header["version"] == 3, "Unsupported Pi session")
        for line in stream:
            digest.update(line)
            row = json.loads(line)
            key = row["id"]
            require(key not in rows and (row["parentId"] is None or row["parentId"] in rows),
                    "Broken Pi session lineage")
            msg = row["message"] if row["type"] == "message" else {}
            body = msg.get("content") or []
            # Omit arguments, tool output, images, reasoning and server notices.
            calls = [b for b in body if b.get("type") == "toolCall"] if msg.get("role") == "assistant" else []
            speech = {}
            if msg.get("role") in {"user", "assistant"} and not msg.get("qqDelivery"):
                text = body if isinstance(body, str) else "".join(b["text"] for b in body if b.get("type") == "text")
                if text or not calls:
                    speech = visible(text)
            rows[key] = dict(item=key, parent=row["parentId"], role=msg.get("role"), speech=speech,
                             time=row["timestamp"], hash=sha256(line).hexdigest(),
                             payload=pi_payload(body) if msg.get("role") == "user" else None,
                             notice=msg.get("qqDelivery"),
                             raw_body=sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
                             if msg.get("role") == "user" else None,
                             controls={c["id"]: c["arguments"] for c in calls if c["name"] in PI_MANAGE},
                             continues={c["id"]: c["arguments"]["continues"] for c in calls
                                        if c["name"] == "execute" and "continues" in c["arguments"]},
                             tasks={c["id"]: pi_payload(pi_assignment(c))
                                    for c in calls
                                    if c["name"] in PI_DISPATCH},
                             calls={c["id"]: c["name"] for c in calls}, stop=msg.get("stopReason"),
                             tool=msg.get("toolName"), call=msg.get("toolCallId"), error=msg.get("isError"),
                             details=msg.get("details") if msg.get("toolName") in PI_CONTROLS else None,
                             link=row.get("data") if row.get("customType") == "qq.execution" else None,
                             edit=row.get("targetId") if row["type"] == "context_edit" else None)
    branch = []
    key = next(reversed(rows))
    while key is not None:
        branch.append(rows[key])
        key = rows[key]["parent"]
    return header, branch[::-1], digest.hexdigest()


def pi_event(row):
    event = {k: row[k] for k in ("role", "time", "item", "hash")}
    if row["notice"]:
        event["role"] = "delivery"
    if row["calls"]:
        event["tools"] = list(row["calls"].values())
    return dict(event, **row["speech"])


def pi_continuation(rows, call, ref):
    # The earlier attempt can predate the captured design. Keep the link,
    # not its authority or a second copy of its work.
    if ref["call"] not in call["continues"] and "continues" not in ref:
        return
    prefix = call["continues"].get(ref["call"])
    target = ref.get("continues")
    require(isinstance(prefix, str) and re.fullmatch('[a-f0-9-]{8,36}', prefix) and isinstance(target, str)
            and str(UUID(target)) == target and target.startswith(prefix) and target != ref["request"]
            and not ref.get("inbox"), "Invalid Pi continuation")
    matches = []
    for row in rows:
        if row is call:
            break
        prior = row["details"] or {}
        if (row["tool"] in {"execute", "execute_outcome"} and not row["error"] and not prior.get("inbox")
                and prior.get("status") == "dispatched" and prior["call"] == row["call"]
                and prior["request"].startswith(prefix)):
            matches.append(prior)
    require(len(matches) == 1 and matches[0]["request"] == target
            and all(matches[0][k] == ref[k] for k in ("parent", "parentFile", "thread")), "Invalid Pi continuation")


def pi_worker(ref, owner, start, task, corrections=(), detailed=False):
    path = Path(ref["workerFile"])
    require(path.parent == Path(ref["parentFile"]).parent / "execution", "Unexpected Pi work location")
    header, rows, digest = pi_branch(path)
    require(header["id"] == ref["worker"] and header["parentSession"] == ref["parentFile"]
            and digest == ref["digest"], "Pi work identity or digest changed")
    require(rows[-1]["link"] == {k: v for k, v in ref.items() if k != "digest"}
            and rows[-1]["parent"] == ref["last"], "Unrelated Pi worker result")
    at = next(i for i, r in enumerate(rows) if r["link"] == start)
    require(any(r["role"] == "user" and r["payload"] == owner["payload"] for r in rows[:at]),
            "Latest owner input missing from Pi worker")
    work = rows[at+1:-1]
    require(work and work[0]["role"] == "user" and work[0]["payload"] == task
            and work[-1]["role"] == "assistant"
            and work[-1]["stop"] == "stop" and not work[-1]["calls"], "Incomplete Pi execution")
    if start["status"] == "dispatched":
        require([r["payload"] for r in work[1:] if r["role"] == "user"] == list(corrections),
                "Pi worker did not receive the reviewed corrections")
    calls = {}
    checked = False
    for row in work:
        if row["role"] == "user":
            checked = False
        calls.update(row["calls"])
        if row["role"] == "toolResult":
            require(not start.get("inspection") or row["tool"] in {"read", "grep", "ls", "find"}
                    or (start["inspection"] == "investigate" and row["tool"] == "bash"),
                    "Unexpected tool in read-only work")
            require(row["tool"] and calls.pop(row["call"], None) == row["tool"], "Unpaired Pi tool result")
            checked = row["error"] is False and (row["tool"] == "prepare_case" if start.get("inbox")
                                                 else row["tool"] in {"read", "grep", "ls", "find", "bash"})
    require(checked and not calls, "Missing final verification on Pi worker")
    job = dict(thread=header["id"], path=str(path), digest=digest, inherited=[owner["item"]],
               call=ref["callEntry"], first=work[0]["item"], last=ref["last"], finished=True)
    if "continues" in ref:
        job["continues"] = ref["continues"]
    if detailed and not start.get("inbox"):
        # Only the checked suffix, never the inherited prefix or tool bodies.
        job["events"] = [pi_event(r) for r in work if r["role"] in {"user", "assistant"}]
        for key in ("request", "taskId", "childThreadId", "revision"):
            if key in ref:
                job[key] = ref[key]
    return job


def pi_capture(path, first=None, detailed=False, publishing=False):
    require(str(path) == os.environ.get("QQ_PI_SESSION_FILE", str(path)), "Unexpected Pi session")
    header, rows, _ = pi_branch(path)
    require(not header.get("parentSession") and Path(header["cwd"]).resolve() == Path.cwd(),
            "Expected the Pi architect session for this checkout")
    require(os.environ.get("QQ_PI_SESSION_LEAF", rows[-1]["item"]) == rows[-1]["item"],
            "Pi branch changed during recording")
    owners = [r for r in rows if r["role"] == "user" and not r["notice"]]
    require(owners, "No Pi owner turn")
    # A T3 delivery is a user-role RPC message, not a new owner request.
    # Include the design at dispatch as well as intervening owner messages.
    outcome = next((r["details"] for r in reversed(rows) if r["details"] and not r["error"]), {})
    if not first:
        first = (outcome.get("owner") if outcome.get("acceptedOwner") else None) or owners[-1]["item"]
        # A side question can be the next dispatch's owner while an earlier
        # task is still pending. Include its dispatch, never half a review.
        active, anchors = {}, {}
        for row in rows:
            if row["role"] == "user" and not row["notice"]:
                anchors[row["item"]] = next(iter(active.values()), row["item"])
            if row["details"] and not row["error"]:
                status = row["details"].get("status")
                key = row["details"].get("request")
                if status == "dispatched":
                    active[key] = anchors[row["details"]["owner"]]
                elif status in {"returned", "cancelled"}:
                    active.pop(key, None)
        first = anchors[first]
    require(any(r["item"] == first for r in owners), "Unknown first design entry")
    selected = rows[next(i for i, r in enumerate(rows) if r["item"] == first):]
    require(not any(r["edit"] for r in selected), "Reconcile edited design history in a fresh turn")
    jobs, events = [], []
    latest = start = delivery = writer = None
    pending, notices, reviews, seen = {}, {}, {}, {}
    for row in selected:
        if row["notice"]:
            batch = row["notice"] if isinstance(row["notice"], list) else [row["notice"]]
            for marker in batch:
                notices[marker["request"]] = (row["item"], marker)
            latest = None
        elif row["role"] == "user":
            notices.clear()
            owner = row
            writer = None
        if row["tool"] in PI_CONTROLS and (row["error"] or row["tool"] in PI_DISPATCH
                                           or row["details"]["status"] != "returned"):
            writer = None
        if row["role"] in {"user", "assistant"}:
            events.append(pi_event(row) if detailed else {k: row[k] for k in ("role", "time", "item", "hash")})
        if row["link"]:
            latest = row["link"]
            if latest["status"] == "started":
                start = latest
            elif latest.get("acceptedOwner"):
                reviews[latest["request"]] = latest
        if row["tool"] in PI_MANAGE and not row["error"]:
            ref = row["details"]
            source = next((r for r in reversed(list(seen.values())) if row["call"] in r["controls"]), None)
            require(source and source["calls"][row["call"]] == row["tool"], "Mismatched Pi control name")
            control = source["controls"][row["call"]]
            key = ref["request"]
            require(key in pending and key == control["request"], "Mismatched Pi task control")
            dispatch, corrections = pending[key]
            action = control["action"]
            if action == "listen":
                require(ref == {"status": "listening", "request": key} and not dispatch.get("inspection")
                        and not dispatch.get("inbox") and key in notices
                        and notices[key][1]["status"] == "returned", "Unverified Pi audio review")
            elif action == "steer":
                require(ref["status"] == "steered" and ref["revision"] == len(corrections)+1,
                        "Mismatched Pi correction")
                corrections.append(pi_payload(f'Correction {ref["revision"]}: {control["instruction"]}'))
            elif action == "cancel":
                del pending[key]
                latest = None
            else:
                require(action == "accept" and control["instruction"].strip() and ref == reviews.pop(key, None)
                        and ref["status"] == "returned" and ref["revision"] == len(corrections)
                        and all(ref[k] == v for k, v in dispatch.items() if k != "status")
                        and ref.get("continues") == dispatch.get("continues")
                        and ref["acceptedOwner"] == owner["item"] and ref["acceptedPayload"] == owner["raw_body"]
                        and notices.get(key) == (ref["delivery"], {
                            k: ref[k] for k in ("status", "request", "taskId", "childThreadId", "revision", "digest")}),
                        "Mismatched Pi review or completion")
                receipt = {k: v for k, v in ref.items() if k not in {"delivery", "acceptedOwner", "acceptedPayload"}}
                jobs.append(pi_worker(receipt, seen[ref["owner"]], dispatch,
                                      seen[ref["callEntry"]]["tasks"][ref["call"]], corrections, detailed))
                if detailed:
                    jobs[-1].update(delivery=ref["delivery"], review=row["item"])
                del pending[key]
                delivery, end, latest = row, len(events), ref
                if not ref.get("inspection") and not ref.get("inbox"):
                    writer = ref
        if row["tool"] in PI_DISPATCH and not row["error"]:
            ref = row["details"]
            if ref and ref["status"] == "dispatched":
                call = seen[ref["callEntry"]]
                require(bool(ref.get("inbox")) == (row["tool"] == "report_issue"), "Mismatched reporting scope")
                pi_continuation(rows, call, ref)
                require(ref.get("inspection") in (None, "read-only", "review", "investigate")
                        and not (ref.get("inbox") and ref.get("inspection"))
                        and ref["request"] not in pending and all(
                            not ref.get("inbox") and not job.get("inbox") and
                            (ref.get("inspection") or job.get("inspection")) for job, _ in pending.values())
                        and ref["owner"] == owner["item"] and ref["call"] == row["call"]
                        and ref["parentFile"] == str(path) and ref["parent"] == header["id"]
                        and call["parent"] == ref["checkpoint"] and call["calls"].get(ref["call"]) == row["tool"],
                        "Mismatched Pi background dispatch")
                pending[ref["request"]] = (ref, [])
                latest = None
                seen[row["item"]] = row
                continue
            require(row["tool"] != "report_issue" and start and ref and latest == ref and ref["status"] == "returned" and ref["owner"] == owner["item"]
                    and ref["parentFile"] == str(path) and ref["parent"] == header["id"]
                    and ref["call"] == row["call"], "Mismatched Pi delivery")
            call = seen[ref["callEntry"]]
            require(call["parent"] == ref["checkpoint"] and call["role"] == "assistant" and
                    call["calls"].get(row["call"]) == row["tool"] and start["callEntry"] == call["item"],
                    "Missing Pi dispatch")
            jobs.append(pi_worker(ref, owner, start, call["tasks"][row["call"]], detailed=detailed))
            delivery = row
            end = len(events)
        seen[row["item"]] = row
    require(jobs and not pending and latest and not latest.get("inbox") and latest == delivery["details"]
            and latest.get("acceptedOwner", latest["owner"]) == owner["item"],
            "No delivered checked Pi work after the current owner input")
    require(not publishing or not latest.get("inspection") or writer, "Read-only work cannot authorize publication")
    parent = dict(thread=header["id"], path=str(path), first=first, last=delivery["item"], events=events[:end])
    return dict(version=1, harness="pi", partial=False, design=parent, work=jobs)


# These are source links, not approvals. Join on the actual native thread AND
# the native turn of the assignment, not a title, a timestamp or the current
# T3 provider (which may have changed again by the time a record is opened).
def discussion(db, design, live):
    pi = "path" in design
    driver = "pi" if pi else "codex"
    native = design["path"] if pi else design["thread"]
    turn = design["first"] if pi else design["events"][0]["turn"]
    matches = db.execute("""
        SELECT t.thread_id, t.project_id, p.provider_thread_id, p.first_run_ordinal,
               r.ordinal, r.run_id, json_extract(r.payload_json,'$.userMessageId')
        FROM orchestration_v2_projection_provider_threads p
        JOIN orchestration_v2_projection_threads t ON t.thread_id=p.thread_id
        JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
            AND r.provider_thread_id=p.provider_thread_id
        JOIN orchestration_v2_projection_provider_turns v ON v.thread_id=r.thread_id
            AND v.provider_thread_id=p.provider_thread_id
            AND v.run_attempt_id=json_extract(r.payload_json,'$.activeAttemptId')
        WHERE p.driver=?
          AND coalesce(json_extract(v.payload_json,'$.nativeThreadRef.nativeId'),
                       json_extract(p.payload_json,'$.nativeThreadRef.nativeId'))=?
          AND coalesce(json_extract(v.payload_json,'$.nativeThreadRef.strength'),
                       json_extract(p.payload_json,'$.nativeThreadRef.strength'))='strong'
          AND json_extract(v.payload_json,'$.nativeTurnRef.nativeId')=?
          AND json_extract(v.payload_json,'$.nativeTurnRef.strength')='strong'
          AND NOT coalesce(json_extract(v.payload_json,'$.promptDropped'),0)
        LIMIT 2""", (driver, native, turn)).fetchall()
    if len(matches) != 1:
        return {"unavailable": "No unique strong T3 assignment anchor"}
    thread, project, provider, first, end, run, message = matches[0]
    if live:
        require(os.getenv("T3CODE_THREAD_ID", thread) == thread and
                os.getenv("QQ_PI_PROJECT_ID", project) == project, "Foreign T3 assignment")
    result = dict(thread=thread, project=project, run=run, message=message, nativeTurn=turn)
    # The most recent inbound transfer names its original source interval.
    # Include the dialogue after it too: the assignment may be several turns
    # later. It is conversation context, not a claim about topic boundaries.
    incoming = db.execute("""
        SELECT r.ordinal, r.run_id, h.context_handoff_id,
               json_extract(h.payload_json,'$.coveredRunOrdinals.from'),
               json_extract(h.payload_json,'$.coveredRunOrdinals.to')
        FROM orchestration_v2_projection_runs r
        LEFT JOIN orchestration_v2_projection_context_handoffs h
          ON h.thread_id=r.thread_id AND h.target_run_id=r.run_id
          AND h.to_provider_thread_id=r.provider_thread_id
          AND h.context_handoff_id=json_extract(r.payload_json,'$.contextHandoffId')
          AND json_extract(h.payload_json,'$.status')='ready'
          AND json_extract(h.payload_json,'$.delivery.status') IN ('injected','inline')
          AND json_extract(h.payload_json,'$.delivery.runId')=r.run_id
          AND json_extract(h.payload_json,'$.delivery.nativeThreadId')=?
        WHERE r.thread_id=? AND r.provider_thread_id=? AND r.ordinal<=?
          AND json_extract(r.payload_json,'$.contextHandoffId') IS NOT NULL
        ORDER BY r.ordinal DESC LIMIT 1""", (native, thread, provider, end)).fetchone()
    if incoming:
        start, target, key, first, last = incoming
        if not key or not (0 < first <= last == start - 1):
            return dict(result, unavailable="Unverified T3 handoff")
        result["handoff"] = dict(id=key, target=target, covered={"from": first, "to": last})
    elif first != 1:
        return dict(result, unavailable="Missing prior T3 handoff")

    # A long-lived conversation can span years. Never silently use a guessed
    # last N turns, or pull an entire unbounded transcript into a Git control.
    result["window"] = [first, end]
    events = []
    size = 0
    # +m.thread_id keeps SQLite on the run index instead of scanning the
    # whole conversation per run. Only owner and visible agent messages.
    for ordinal, source, route, item, role, text in db.execute("""
        SELECT r.ordinal, r.run_id, r.provider_instance_id, m.message_id, m.role, json_extract(m.payload_json,'$.text')
        FROM orchestration_v2_projection_runs r
        JOIN orchestration_v2_projection_messages m ON m.run_id=r.run_id AND +m.thread_id=r.thread_id
        WHERE r.thread_id=? AND r.ordinal BETWEEN ? AND ? AND (r.ordinal<? OR m.message_id=?)
          AND ((m.role='user' AND json_extract(m.payload_json,'$.createdBy')='user') OR
               (m.role='assistant' AND json_extract(m.payload_json,'$.creationSource')='provider'))
        ORDER BY r.ordinal, m.created_at, m.message_id LIMIT 1001""", (thread, first, end, end, message)):
        size += len(text or "")
        if len(events) >= 1000 or size > 2_000_000:
            return dict(result, unavailable="T3 dialogue exceeds private archive limit")
        events.append(dict(run=source, ordinal=ordinal, provider=route, message=item, role=role, **visible(text)))
    if not events or events[-1]["role"] != "user" or events[-1]["message"] != message:
        return dict(result, unavailable="Missing T3 owner message")
    if incoming and not any(e["role"] == "user" and e["ordinal"] < start for e in events):
        return dict(result, unavailable="No original owner dialogue in T3 handoff")
    result["dialogue"] = events
    return result


def context(design, live=False):
    path = Path(os.getenv("T3CODE_HOME") or Path.home() / ".t3") / "userdata/statev2.sqlite"
    if not path.is_file():
        return {"unavailable": "No T3 projection"}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            return discussion(db, design, live)
    except (sqlite3.Error, KeyError, TypeError, json.JSONDecodeError):
        return {"unavailable": "T3 projection incomplete"}


def archive(record):
    raw = json.dumps(record, sort_keys=True, ensure_ascii=False, indent=2).encode() + b"\n"
    digest = sha256(raw).hexdigest()
    require(STORE.is_absolute() and not any((p / ".git").exists()
            for p in (STORE.resolve(), *STORE.resolve().parents)), "Store records outside Git")
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not STORE.is_symlink() and not STORE.stat().st_mode & 0o077, "Use a private record directory")
    target = STORE / (digest + ".json")
    with tempfile.NamedTemporaryFile(dir=STORE) as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
        try:
            os.link(f.name, target)
        except FileExistsError:
            require(not target.is_symlink() and target.read_bytes() == raw, "Damaged record")
    return digest


def read(ref):
    title = None
    if not re.fullmatch("[0-9a-f]{64}", ref):
        commit = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                          ref + "^{commit}"], text=True).strip()
        fmt = "--format=%H %s%n%(trailers:key=" + TRAILER + ",valueonly)"
        text = subprocess.check_output(["git", "show", "--no-notes", "-s", fmt, commit], text=True)
        title, _, ref = text.partition("\n")
        if not ref.strip():
            parents = subprocess.check_output(["git", "show", "-s", "--format=%P", commit], text=True).split()
            if len(parents) > 1:
                hits = subprocess.check_output(["git", "log", "--no-notes", "--grep=^" + TRAILER + ":",
                                                fmt, parents[0] + ".." + commit], text=True)
                title, _, ref = hits.partition("\n")
        ref = ref.strip()
        require(re.fullmatch("[0-9a-f]{64}", ref), "Expected one Workflow-Record trailer. Try the recorded child commit")
    file = STORE / (ref + ".json")
    require(not file.is_symlink(), "Unexpected record link")
    raw = file.read_bytes()
    require(sha256(raw).hexdigest() == ref, "Damaged record")
    record = json.loads(raw)
    if title:
        if record["version"] == 2:
            commit, subject = title.split(" ", 1)
            tree = subprocess.check_output(["git", "rev-parse", commit + "^{tree}"], text=True).strip()
            require(subject == record["description"] and tree == record["tree"],
                    "Record does not match Git subject and tree")
        print(title)
    return record


def check(ref, expected=None, pi_session=None):
    record = read(ref)
    if expected is not None:
        require(record == expected, "The recorded change differs from the staged record")
    require(record["partial"] is False, "Test snapshot only")
    saved = record["design"]
    if record.get("harness") == "pi":
        path = Path(saved["path"])
        require(not pi_session or path == pi_session, "Wrong Pi session")
        # Context is historical evidence only. Rebuild the live native receipt
        # exactly as before; never admit an archived T3 message as an owner.
        current = pi_capture(path, saved["first"], detailed=record["version"] == 2)
        require(current["design"] == saved and current["work"] == record["work"], "Pi design or evidence changed")
        return record
    require(not pi_session, "Expected a Pi record")
    if record["version"] == 2:
        require(os.getenv("CODEX_THREAD_ID", saved["thread"]) == saved["thread"], "Wrong Codex session")
    live = design(saved["thread"], saved["events"][0]["turn"])

    def users(section):
        return [e for e in section["events"] if e["role"] == "user"]

    require(users(saved) == users(live), "Owner input changed. Reconcile before adoption")
    return record


def commit_change(record, digest, subject):
    require(subject.strip() and len(subject.splitlines()) == 1
            and not subject.lower().startswith(TRAILER.lower() + ":"),
            "Supply a one-line change description")
    parent = record["design"]
    if record.get("harness") == "pi":
        # A side question may be the newest message. pi_capture validates
        # the reviewed delivery against that owner, not just the dispatch.
        valid = bool(record["work"][-1].get("inherited"))
    else:
        latest = next(e for e in reversed(parent["events"]) if e["role"] == "user")
        valid = any(j.get("finished") and j.get("inherited") and
                    (latest["item"] in j["inherited"] or parent.get("reconciled") == latest["item"]) and
                    next(iter(j["turns"].values()))["root"] == next(reversed(parent["turns"]))
                    for j in record["work"])
    require(valid, "No completed fork inherited the selected owner input. Review the work before committing")
    check(digest, expected=record)
    # Keep configured identities. A service checkout can lack both user keys.
    git = ["git"]
    if subprocess.run(["git", "var", "GIT_AUTHOR_IDENT"], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        git.extend(["-c", "user.name=Codex", "-c", "user.email=codex@openai.com"])
    subprocess.run(git + ["commit", "-m", subject, "--trailer", TRAILER + ": " + digest], check=True)
    check("HEAD", expected=record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pi-session", type=Path, help="Active Pi architect JSONL, using user entry IDs for --from")
    commands = parser.add_subparsers(required=True, dest="command")
    capture_args = argparse.ArgumentParser(add_help=False)
    capture_args.add_argument("--from", dest="first", help="First design turn UUID (default current turn)")
    capture_args.add_argument("--work", action="append", help="Child UUID or /root/name (default automatic)")
    capture_args.add_argument("--reconciled", help="Confirm work has been reconciled with this latest owner item ID")
    make = commands.add_parser("capture", parents=[capture_args], help="Print a commit trailer for this native session")
    make.add_argument("--partial", action="store_true", help="Allow an unfinished test snapshot")
    commit = commands.add_parser("commit", parents=[capture_args], help="Record and commit the staged change")
    commit.add_argument("-m", required=True, dest="subject")
    show = commands.add_parser("show", help="Verify and reopen from Git or a record digest")
    show.add_argument("ref", nargs="?", default="HEAD")
    show.add_argument("--section", choices=["design", "work"])
    verify = commands.add_parser("check", help="Reject partial snapshots or newer owner input before adoption")
    verify.add_argument("check", nargs="?", default="HEAD", metavar="ref")
    args = parser.parse_args()
    if hasattr(args, "check"):
        record = check(args.check, pi_session=args.pi_session)
        print("Recorded owner messages match the local session")
        history = record.get("history")
        if not history:
            print("Earlier T3 context not pinned (legacy record or capture)")
        elif "unavailable" in history:
            print("Earlier T3 context unavailable:", history["unavailable"])
        else:
            print("T3 context pinned for runs %d–%d; not a design completeness check" % tuple(history["window"]))
    elif hasattr(args, "ref"):
        record = read(args.ref)
        # Never change the bytes or provenance of a legacy record. Recovered
        # source dialogue is explicitly not vouched for by its old trailer.
        if args.section != "work":
            history = record.pop("history", None)
            record["design"]["context"] = (dict(history, pinned="dialogue" in history) if history is not None
                                             else dict(context(record["design"]), pinned=False))
        print(json.dumps(record[args.section] if args.section else record, ensure_ascii=False, indent=2))
    else:
        if args.pi_session:
            require(not (args.work or args.reconciled or getattr(args, "partial", False)),
                    "Pi takes only a complete, delivered execution from this branch")
            record = pi_capture(args.pi_session, args.first, detailed=args.command == "commit", publishing=args.command == "commit")
        else:
            record = capture(os.environ["CODEX_THREAD_ID"], args.first, args.work,
                             getattr(args, "partial", False), args.reconciled)
        if args.command == "commit":
            args.subject = args.subject.strip()
            require(not SENSITIVE.search(args.subject), "Remove sensitive text from the commit description")
            record.update(version=2, description=args.subject, history=context(record["design"], live=True),
                          tree=subprocess.check_output(["git", "write-tree"], text=True).strip())
        digest = archive(record)
        trailer = TRAILER + ": " + digest
        if args.command == "capture":
            print(trailer)
            return
        commit_change(record, digest, args.subject)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, StopIteration) as error:
        sys.exit("Change record unavailable: " + str(error))
