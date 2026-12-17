"""Keep a private, immutable transcript index. The commit subject is the title.

Run commit -m 'Describe the change' with staged paths. Use show HEAD to reopen.
Only visible dialogue is copied. Tool activity and encrypted messages are pointers.
"""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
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
            if text and not SENSITIVE.search(text):
                entry["text"] = text
            else:
                entry["omitted"] = "restricted or non-text"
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
PI_CONTROLS = PI_DISPATCH | {"control_outcome"}


def pi_payload(content):
    body = [{"type": "text", "text": content}] if isinstance(content, str) else content
    return sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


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
            # Keep only identifiers and fingerprints in the private index.
            calls = [b for b in body if b.get("type") == "toolCall"] if msg.get("role") == "assistant" else []
            rows[key] = dict(item=key, parent=row["parentId"], role=msg.get("role"),
                             time=row["timestamp"], hash=sha256(line).hexdigest(),
                             payload=pi_payload(body) if msg.get("role") == "user" else None,
                             notice=msg.get("qqDelivery"),
                             raw_body=sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
                             if msg.get("role") == "user" else None,
                             controls={c["id"]: c["arguments"] for c in calls if c["name"] == "control_outcome"},
                             tasks={c["id"]: pi_payload(c["arguments"].get("issue" if c["name"] == "report_issue" else "outcome"))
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


def pi_worker(ref, owner, start, task, corrections=()):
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
            require(row["tool"] and calls.pop(row["call"], None) == row["tool"], "Unpaired Pi tool result")
            checked = row["error"] is False and (row["tool"] == "prepare_case" if start.get("inbox")
                                                 else row["tool"] in {"read", "grep", "ls", "find", "bash"})
    require(checked and not calls, "Missing final verification on Pi worker")
    return dict(thread=header["id"], path=str(path), digest=digest, inherited=[owner["item"]],
                call=ref["callEntry"], first=work[0]["item"], last=ref["last"], finished=True)


def pi_capture(path, first=None):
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
        active, anchors = None, {}
        for row in rows:
            if row["role"] == "user" and not row["notice"]:
                anchors[row["item"]] = active or row["item"]
            if row["details"] and not row["error"]:
                status = row["details"].get("status")
                if status == "dispatched":
                    active = anchors[row["details"]["owner"]]
                elif status in {"returned", "cancelled"}:
                    active = None
        first = anchors[first]
    require(any(r["item"] == first for r in owners), "Unknown first design entry")
    selected = rows[next(i for i, r in enumerate(rows) if r["item"] == first):]
    require(not any(r["edit"] for r in selected), "Reconcile edited design history in a fresh turn")
    jobs, events = [], []
    latest = start = delivery = notice = dispatch = None
    corrections = []
    seen = {}
    for row in selected:
        if row["notice"]:
            notice = row
            latest = None
        elif row["role"] == "user":
            owner = row
        if row["role"] in {"user", "assistant"}:
            events.append({k: row[k] for k in ("role", "time", "item", "hash")})
        if row["link"]:
            latest = row["link"]
            if latest["status"] == "started":
                start = latest
        if row["tool"] == "control_outcome" and not row["error"]:
            ref = row["details"]
            control = next(r["controls"][row["call"]] for r in reversed(list(seen.values()))
                           if row["call"] in r["controls"])
            require(dispatch and ref["request"] == control["request"] == dispatch["request"],
                    "Mismatched Pi task control")
            action = control["action"]
            if action == "steer":
                require(ref["status"] == "steered" and ref["revision"] == len(corrections)+1,
                        "Mismatched Pi correction")
                corrections.append(pi_payload(f'Correction {ref["revision"]}: {control["instruction"]}'))
            elif action == "cancel":
                dispatch = latest = None
            else:
                require(action == "accept" and control["instruction"].strip() and ref == latest
                        and ref["status"] == "returned" and ref["revision"] == len(corrections)
                        and all(ref[k] == v for k, v in dispatch.items() if k != "status")
                        and ref["acceptedOwner"] == owner["item"] and ref["acceptedPayload"] == owner["raw_body"]
                        and notice and notice["item"] == ref["delivery"] and notice["notice"] == {
                            k: ref[k] for k in ("status", "request", "taskId", "childThreadId", "revision", "digest")},
                        "Mismatched Pi review or completion")
                receipt = {k: v for k, v in ref.items() if k not in {"delivery", "acceptedOwner", "acceptedPayload"}}
                jobs.append(pi_worker(receipt, seen[ref["owner"]], dispatch,
                                      seen[ref["callEntry"]]["tasks"][ref["call"]], corrections))
                delivery, end, dispatch = row, len(events), None
        if row["tool"] in PI_DISPATCH and not row["error"]:
            ref = row["details"]
            if ref and ref["status"] == "dispatched":
                call = seen[ref["callEntry"]]
                require(bool(ref.get("inbox")) == (row["tool"] == "report_issue"), "Mismatched reporting scope")
                require(not dispatch and ref["owner"] == owner["item"] and ref["call"] == row["call"]
                        and ref["parentFile"] == str(path) and ref["parent"] == header["id"]
                        and call["parent"] == ref["checkpoint"] and call["calls"].get(ref["call"]) == row["tool"],
                        "Mismatched Pi background dispatch")
                dispatch, corrections, latest, notice = ref, [], None, None
                seen[row["item"]] = row
                continue
            require(row["tool"] != "report_issue" and start and ref and latest == ref and ref["status"] == "returned" and ref["owner"] == owner["item"]
                    and ref["parentFile"] == str(path) and ref["parent"] == header["id"]
                    and ref["call"] == row["call"], "Mismatched Pi delivery")
            call = seen[ref["callEntry"]]
            require(call["parent"] == ref["checkpoint"] and call["role"] == "assistant" and
                    call["calls"].get(row["call"]) == row["tool"] and start["callEntry"] == call["item"],
                    "Missing Pi dispatch")
            jobs.append(pi_worker(ref, owner, start, call["tasks"][row["call"]]))
            delivery = row
            end = len(events)
        seen[row["item"]] = row
    require(jobs and not dispatch and latest and not latest.get("inbox") and latest == delivery["details"]
            and latest.get("acceptedOwner", latest["owner"]) == owner["item"],
            "No delivered checked Pi work after the current owner input")
    parent = dict(thread=header["id"], path=str(path), first=first, last=delivery["item"], events=events[:end])
    return dict(version=1, harness="pi", partial=False, design=parent, work=jobs)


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
        print(title)
    file = STORE / (ref + ".json")
    require(not file.is_symlink(), "Unexpected record link")
    raw = file.read_bytes()
    require(sha256(raw).hexdigest() == ref, "Damaged record")
    return json.loads(raw)


def check(ref, expected=None, pi_session=None):
    record = read(ref)
    if expected is not None:
        require(record == expected, "The recorded change differs from the staged record")
    require(record["partial"] is False, "Test snapshot only")
    saved = record["design"]
    if record.get("harness") == "pi":
        path = Path(saved["path"])
        require(not pi_session or path == pi_session, "Wrong Pi session")
        require(record == pi_capture(path, saved["first"]), "Pi design or evidence changed")
        return
    require(not pi_session, "Expected a Pi record")
    live = design(saved["thread"], saved["events"][0]["turn"])

    def users(section):
        return [e for e in section["events"] if e["role"] == "user"]

    require(users(saved) == users(live), "Owner input changed. Reconcile before adoption")


def commit_change(record, digest, subject):
    require(subject.strip() and len(subject.splitlines()) == 1
            and not subject.lower().startswith(TRAILER.lower() + ":"),
            "Supply a one-line change description")
    require(any(j.get("inherited") for j in record["work"]),
            "No completed fork inherited the selected owner input. Review the work before committing")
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
        check(args.check, pi_session=args.pi_session)
        print("Recorded owner messages match the local session")
    elif hasattr(args, "ref"):
        record = read(args.ref)
        print(json.dumps(record[args.section] if args.section else record, ensure_ascii=False, indent=2))
    else:
        if args.pi_session:
            require(not (args.work or args.reconciled or getattr(args, "partial", False)),
                    "Pi takes only a complete, delivered execution from this branch")
            record = pi_capture(args.pi_session, args.first)
        else:
            record = capture(os.environ["CODEX_THREAD_ID"], args.first, args.work,
                             getattr(args, "partial", False), args.reconciled)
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
