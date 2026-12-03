"""Private outcomes and send receipts for one local T3 planner. See PLANNER.md."""

import argparse
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import quote
from uuid import uuid4


GOAL_REQUEST = ("I explicitly request one Codex goal for this brief with token_budget 3000000 as a runaway backstop. "
                "At the limit, report verified progress, unmet criteria and preserved state. "
                "Claim completion only when the assigned endpoint passes.")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def require_text(obj, *keys):
    require(isinstance(obj, dict), "expected an object")
    for key in keys:
        require(nonempty(obj.get(key)), f"missing or empty {key}")


@contextmanager
def write_lock(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "outcomes.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield  # Closing the descriptor also releases the lock on failure.


def save(path, state):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".outcomes-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            json.dump(state, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def read(path, thread):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return dict(thread=thread, revision=0, rows={}, briefs={}, events={}, sends={})
    require(state["thread"] == thread, "ledger belongs to another thread")
    return state


def local_message(item, thread, kind):
    require(item.get("sourceThreadId") == thread and item.get("visibility") == "local"
            and item.get("type") == kind and item.get("senderThreadId") is None,
            "expected an original local message in the planner thread")
    require_text(item, "itemId", "text")
    require(type(item.get("position")) is int and item["position"] >= 0
            and item.get("textTruncated") is False, "read the complete positioned message")


def pending(send):
    return not (send["receipt"] or send.get("replacement") or send.get("withdrawal"))


def display(state, row, text, item):
    """row, text (exact endorsed brief), item (its structured assistant message)"""
    local_message(item, state["thread"], "assistant_message")
    require(nonempty(row) and nonempty(text) and text in item["text"], "brief must appear in the displayed message")
    version = item["itemId"] + "/" + digest(text)
    previous = state["briefs"].get(row)
    if previous and previous["version"] == version:
        return version
    if previous:
        require(item["position"] > previous["position"], "display is stale")
        for send in state["sends"].values():
            require(send.get("briefRow") != row or not pending(send),
                    "reconcile the outstanding dispatch before replacing its brief")
    state["briefs"][row] = dict(version=version, text=text, position=item["position"], approval=None)
    current = state["rows"].get(row, {})
    state["rows"][row] = dict(subject=current.get("subject", row), authority="awaiting owner agreement",
                              evidence=item["itemId"], verdict="brief displayed", question=item["text"],
                              nextActor="owner", nextAction="agree to or revise the brief",
                              handles={**current.get("handles", {}), "briefVersion": version})
    return version


def current_brief(state, row, version):
    brief = state["briefs"][row]
    require(brief["version"] == version, "stale brief version")
    return brief


def approve(state, row, version, scope, item):
    """row, version, scope, item (structured ordinary owner reply to that display)"""
    brief = current_brief(state, row, version)
    local_message(item, state["thread"], "user_message")
    require(item.get("createdBy") == "user" and item.get("creationSource") in ("web", "mobile"),
            "brief approval requires ordinary owner chat")
    require(nonempty(scope) and item["position"] > brief["position"], "approval must cover this display")
    approval = dict(itemId=item["itemId"], position=item["position"], source=item["creationSource"],
                    text=item["text"], scope=scope, version=version)
    require(brief["approval"] in (None, approval), "this version already has a recorded approval")
    if brief["approval"] is None:
        brief["approval"] = approval
        state["rows"][row].update(authority=item["itemId"] + " / " + scope, question=None,
                                  verdict="brief approved", nextActor="planner", nextAction="commission worker")
    return approval


def make_send(state, operation, caller, payload, **context):
    require(nonempty(caller), "supply the verified local MCP caller namespace")
    payload = payload.copy()
    request = payload.setdefault("clientRequestId", str(uuid4()))
    require(nonempty(request) and request not in state["sends"], "clientRequestId missing or already used")
    if operation == "delegate-task":
        require_text(payload, "task")
        require("environmentId" not in payload.get("target", {}), "omit environmentId for local dispatch")
    elif operation == "thread-send":
        require_text(payload, "threadId", "message")
    else:
        raise ValueError("unsupported send operation")
    require("environmentId" not in payload, "local sends only")

    def part(value):
        return quote(value, safe="~()*!.'-")  # T3 stableCommandId uses encodeURIComponent.

    suffix = f"mcp:{part(caller)}:{operation}:{part(request)}"
    send = dict(operation=operation, caller=caller, payload=payload, commandId="command:" + suffix,
                receipt=None, **context)
    state["sends"][request] = send
    return send


def dispatch(state, row, version, base, caller, workerRevision, workerDigest, payload):
    """row, version, base, caller, workerRevision, workerDigest, payload (delegate options with research/implementation role)"""
    brief = current_brief(state, row, version)
    require(brief["approval"] and nonempty(base), "record approval and name the base first")
    require("task" not in payload, "the ledger builds the task from the endorsed brief")
    role = payload.get("role")
    require(role in ("research", "implementation"), "use research or implementation (including previews)")
    worker = Path(__file__).absolute().with_name("WORKER.md")
    require(nonempty(workerRevision) and hashlib.sha256(worker.read_bytes()).hexdigest() == workerDigest,
            "installed worker contract does not match the supplied profile pins")
    task = [brief["text"], f"Read {worker} at source revision {workerRevision}. Verify SHA-256 {workerDigest}.",
            f"Original base or reference revision: {base}"]
    payload = payload.copy()
    target = dict(payload.get("target", {}))
    require(target.setdefault("model", "gpt-6.2-astra") == "gpt-6.2-astra", "this brief requires Astra")
    options = target.setdefault("options", {"reasoningEffort": "high"})
    if isinstance(options, list):
        efforts = [option["value"] for option in options if option["id"] == "reasoningEffort"]
        require(efforts == ["high"], "use high reasoning effort")
    else:
        require(isinstance(options, dict) and options.get("reasoningEffort") == "high", "use high reasoning effort")
    payload["target"] = target
    if role == "implementation":
        require(payload.setdefault("isolation", "worktree") == "worktree", "use an isolated worktree")
        task.append(GOAL_REQUEST)
    payload["task"] = "\n\n".join(task)
    for send in state["sends"].values():
        if send.get("briefRow") == row and send["brief"]["version"] == version and not send.get("replacement"):
            require(not send.get("withdrawal"), "dispatch withdrawn; obtain a newly agreed brief")
            payload.setdefault("clientRequestId", send["payload"]["clientRequestId"])
            require(send["caller"] == caller and send["base"] == base and send["payload"] == payload,
                    "dispatch already recorded with different arguments")
            return send
    send = make_send(state, "delegate-task", caller, payload, briefRow=row, brief=brief, base=base)
    state["rows"][row].update(verdict="dispatch pending", nextActor="planner", nextAction="reconcile dispatch",
                              sendId=send["payload"]["clientRequestId"])
    return send


def record(state, rows, taskId=None, resultId=None, itemId=None):
    """rows (map of outcome IDs to full rows), plus either taskId + resultId or an original decision/checkpoint itemId"""
    if taskId is None and resultId is None:
        require(nonempty(itemId), "name the decision or checkpoint item")
        key = [itemId]
    else:
        require(nonempty(taskId) and nonempty(resultId) and itemId is None, "name the task AND transfer or child run")
        key = [taskId, resultId]
    event_key = json.dumps(key, ensure_ascii=False)
    if event_key in state["events"]:
        return state["events"][event_key]
    require(isinstance(rows, dict) and rows, "record at least one outcome")
    snapshot = {}
    for row_id, data in rows.items():
        require(nonempty(row_id), "name the outcome")
        row = data.copy()
        require_text(row, "subject", "authority", "evidence", "verdict", "nextActor", "nextAction")
        require("question" in row and (row["question"] is None or nonempty(row["question"]))
                and isinstance(row.get("handles"), dict), "supply question (or null) and handles")
        action = row.pop("send", None)
        require("sendId" not in row, "give the send payload; the ledger records its identity")
        if action is not None:
            after = action.get("after", {"nextActor": "worker", "nextAction": "return revised result"})
            require_text(after, "nextActor", "nextAction")
            send = make_send(state, "thread-send", action["caller"], action["payload"],
                             outcome=row_id, event=key, after=after)
            row["sendId"] = send["payload"]["clientRequestId"]
        snapshot[row_id] = row
    state["events"][event_key] = snapshot
    state["rows"].update(snapshot)
    return snapshot


def replay(state, request, caller):
    """request (original clientRequestId), caller (current verified namespace); returns exact send arguments"""
    send = state["sends"][request]
    require(send["caller"] == caller, "caller changed; reconcile the original command receipt and tasks")
    require(pending(send), "send is already resolved")
    if "briefRow" in send:
        current_brief(state, send["briefRow"], send["brief"]["version"])
    return send["payload"]


def acknowledge(state, request, receipt):
    """request, receipt (original commandId and taskId/childThreadId or exact threadId/messageId, plus any wake)"""
    send = state["sends"][request]
    require((pending(send) or send["receipt"]) and receipt.get("commandId") == send["commandId"], "wrong send receipt")
    if send["operation"] == "delegate-task":
        require_text(receipt, "taskId", "childThreadId")
        identity = ("taskId", "childThreadId")
    else:
        require(receipt.get("threadId") == send["payload"]["threadId"] and
                receipt.get("messageId") == send["commandId"].replace("command:", "message:", 1),
                "receipt is not for this action's message")
        identity = ("threadId", "messageId")
    if send["receipt"]:
        require(all(receipt[k] == send["receipt"][k] for k in identity), "conflicting receipt")
        return send["receipt"]

    send["receipt"] = receipt
    row = state["rows"][send.get("briefRow") or send["outcome"]]
    # A later return or owner decision may already have advanced this row.
    if row.get("sendId") == request:
        for key in ("taskId", "childThreadId", "messageId", "runId", "next"):
            if key in receipt:
                row["handles"][key] = receipt[key]
        after = send.get("after", {"nextActor": "worker", "nextAction": "return assigned outcome"})
        row.update(nextActor=after["nextActor"], nextAction=after["nextAction"])
        if send["operation"] == "delegate-task":
            row["verdict"] = "commissioned"
    return receipt


def replace_absent(state, request, caller, absentCommandId, proof):
    """Incumbent only: request, new caller, absentCommandId, proof of old caller drain and definitive nonacceptance"""
    old = state["sends"][request]
    require(pending(old) and old["caller"] != caller,
            "only an unresolved original send after a namespace change can be replaced")
    require(absentCommandId == old["commandId"] and nonempty(proof), "prove original command nonacceptance")
    payload = old["payload"].copy()
    del payload["clientRequestId"]
    context = {k: old[k] for k in ("briefRow", "brief", "base", "outcome", "event", "after") if k in old}
    if "briefRow" in context:
        current_brief(state, old["briefRow"], old["brief"]["version"])
    new = make_send(state, old["operation"], caller, payload, **context)
    old.update(replacement=new["payload"]["clientRequestId"], nonacceptanceProof=proof)
    row = state["rows"][old.get("briefRow") or old["outcome"]]
    if row.get("sendId") == request:
        row["sendId"] = old["replacement"]
    return new


def withdraw_absent(state, request, absentCommandId, proof, authority):
    """request, absentCommandId, definitive nonacceptance proof, original authority withdrawing this send"""
    send = state["sends"][request]
    require(pending(send) and absentCommandId == send["commandId"] and nonempty(proof) and nonempty(authority),
            "withdrawal requires the pending command, nonacceptance proof and changed authority")
    send["withdrawal"] = dict(proof=proof, authority=authority)
    row = state["rows"][send.get("briefRow") or send["outcome"]]
    if row.get("sendId") == request:
        row.update(verdict="withdrawn", nextActor="none", nextAction="none", authority=authority)
    return send["withdrawal"]


OPERATIONS = {fn.__name__: fn for fn in
              (display, approve, dispatch, record, replay, acknowledge, replace_absent, withdraw_absent)}


def run(home, thread, operation, data, expected_revision=None):
    require(nonempty(thread), "T3CODE_THREAD_ID is required")
    path = Path(home) / "astra-planner" / "threads" / digest(thread) / "outcomes.json"
    if operation in ("show", "status", "handover"):
        state = read(path, thread)
        if operation == "show":
            return state
        if operation == "status":
            return [{k: row[k] for k in ("subject", "verdict", "nextActor", "nextAction")} for row in state["rows"].values()]
        outstanding = [key for key, send in state["sends"].items() if pending(send)]
        require(not outstanding, f"unresolved sends keep the incumbent responsible: {outstanding}")
        return {"sendsDrainedAtRevision": state["revision"]}
    with write_lock(path.parent):
        state = read(path, thread)
        require(expected_revision is None or state["revision"] == expected_revision, "ledger changed; reread it")
        before = deepcopy(state)
        result = OPERATIONS[operation](state, **data)
        if state != before:
            state["revision"] += 1
            save(path, state)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="Write operations take one UTF-8 JSON object on stdin.\n" +
                                     "\n".join(f"{name}: {fn.__doc__}" for name, fn in OPERATIONS.items()))
    parser.add_argument("operation", choices=["show", "status", "handover", *OPERATIONS])
    parser.add_argument("--at", type=int, help="require this ledger revision on a write")
    args = parser.parse_args()
    try:
        data = {} if args.operation in ("show", "status", "handover") else json.loads(sys.stdin.buffer.read())
        result = run(os.getenv("T3CODE_HOME") or Path.home() / ".t3", os.getenv("T3CODE_THREAD_ID"),
                     args.operation, data, args.at)
        print(json.dumps(result, ensure_ascii=True))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"ledger: {exc}\n")


if __name__ == "__main__":
    main()
