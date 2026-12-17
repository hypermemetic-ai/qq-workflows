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


def check(ref, expected=None):
    record = read(ref)
    if expected is not None:
        require(record == expected, "The recorded change differs from the staged record")
    require(record["partial"] is False, "Test snapshot only")
    saved = record["design"]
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
        check(args.check)
        print("Recorded owner messages match the local session")
    elif hasattr(args, "ref"):
        record = read(args.ref)
        print(json.dumps(record[args.section] if args.section else record, ensure_ascii=False, indent=2))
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
