"""Private outcomes and send receipts for one local T3 planner. See PLANNER.md."""

import argparse
from contextlib import closing, contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import quote, unquote
from uuid import uuid4


GOAL_REQUEST = ("I explicitly request one Codex goal for this brief with token_budget 3000000 as a runaway backstop. "
                "At the limit, report verified progress, unmet criteria and preserved state. "
                "Claim completion only when the assigned endpoint passes.")

WORKER_MODEL = "gpt-6.3-astra"
WORKER_EFFORT = "high"


def current_route(payload):
    target = payload.get("target", {})
    require(target.get("providerInstanceId") == "codex" and target.get("model") == WORKER_MODEL
            and target.get("driverKind", "codex") == "codex",
            f"use {WORKER_MODEL} on codex; reconcile old requests before reissuing")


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


def verify_owner_message(state, db, item):
    local_message(item, state["thread"], "user_message")
    require(item.get("createdBy") == "user" and item.get("creationSource") in ("web", "mobile"),
            "brief approval requires ordinary owner chat")
    require("scheduledTaskId" not in item, "scheduled tasks cannot approve a brief")
    require_text(item, "messageId")
    # timelineItem() omits scheduledTaskId, even for a scheduled user/web "yes".
    original = db.execute("""
        SELECT m.payload_json, json_type(i.payload_json, '$.scheduledTaskId')
        FROM orchestration_v2_projection_turn_items i
        JOIN orchestration_v2_projection_messages m
          ON m.thread_id = i.thread_id AND m.message_id = json_extract(i.payload_json, '$.messageId')
        WHERE i.thread_id = ? AND i.turn_item_id = ? AND i.type = 'user_message' AND m.message_id = ?
    """, (state["thread"], item["itemId"], item["messageId"])).fetchone()
    require(original is not None, "original local approval message unavailable")
    message = json.loads(original[0])
    require(original[1] is None and "scheduledTaskId" not in message, "scheduled tasks cannot approve a brief")
    require(message.get("role") == "user" and message.get("createdBy") == "user"
            and message.get("creationSource") == item["creationSource"] and message.get("senderThreadId") is None
            and message.get("text") == item["text"], "owner reply differs from its original message")


def approve(state, db, row, version, scope, item):
    """row, version, scope, item (structured ordinary owner reply to that display)"""
    brief = current_brief(state, row, version)
    verify_owner_message(state, db, item)
    require(nonempty(scope) and item["position"] > brief["position"], "approval must cover this display")
    approval = dict(itemId=item["itemId"], messageId=item["messageId"], position=item["position"], source=item["creationSource"],
                    text=item["text"], scope=scope, version=version)
    require(brief["approval"] in (None, approval), "this version already has a recorded approval")
    if brief["approval"] is None:
        brief["approval"] = approval
        state["rows"][row].update(authority=item["itemId"] + " / " + scope, question=None,
                                  verdict="brief approved", nextActor="planner", nextAction="commission worker")
    return approval


def assign(state, db, row, text, scope, item):
    """row, text (internal assignment), scope (authorized outcome), item (original ordinary owner message)"""
    verify_owner_message(state, db, item)
    require(nonempty(row) and nonempty(text) and nonempty(scope), "give a row, assignment and authorized scope")
    version = item["itemId"] + "/" + digest(json.dumps([row, scope, text], ensure_ascii=False))
    if row in state["briefs"]:
        require(state["briefs"][row]["version"] == version, "use a new assignment row or reconcile the existing brief")
        return version
    approval = dict(itemId=item["itemId"], messageId=item["messageId"], position=item["position"],
                    source=item["creationSource"], text=item["text"], scope=scope, version=version)
    state["briefs"][row] = dict(version=version, text=text, position=item["position"], approval=approval)
    current = state["rows"].get(row, {})
    state["rows"][row] = {**current, "subject": current.get("subject", row), "authority": scope,
                          "evidence": item["itemId"], "verdict": "assignment authorized", "question": None,
                          "nextActor": "planner", "nextAction": "commission worker",
                          "handles": {**current.get("handles", {}), "briefVersion": version}}
    return version


def make_send(state, operation, caller, payload, **context):
    require(caller is None or nonempty(caller), "omit the caller namespace when unknown")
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

    send = dict(operation=operation, caller=caller, payload=payload, receipt=None, **context)
    state["sends"][request] = send
    return send


def file_pin(path):
    require(nonempty(path) and Path(path).is_absolute(), f"use an absolute file path: {path}")
    return f"{path} (SHA-256 {hashlib.sha256(Path(path).read_bytes()).hexdigest()})"


def bind_workflow(state, paths, authority):
    """paths (absolute workflow files this thread's assignments must follow; [] unbinds), authority (owner item or decision)"""
    require(isinstance(paths, list) and nonempty(authority), "give the workflow paths and their authority")
    for path in paths:
        file_pin(path)
    state["workflows"] = dict(paths=paths, authority=authority)
    return state["workflows"]


def method_lines(state, role, method):
    """Carry the thread's bound workflow and the brief's method evidence into the worker packet."""
    bound = state.get("workflows", {}).get("paths", [])
    lines = [f"Applicable workflow: read {file_pin(path)} before acting and follow it." for path in bound]
    if method is None and not (bound and role == "implementation"):
        return lines
    require(isinstance(method, dict) and nonempty(method.get("operation")),
            "this thread has a bound workflow: give method.operation and evidence or feasibility")
    lines.append(f"Operation the brief relies on: {method['operation']}")
    evidence = method.get("evidence", [])
    require(isinstance(evidence, list), "method.evidence is a list of absolute paths")
    if method.get("feasibility") is True:
        lines.append("This is a limited feasibility test. Stop at its finding; start no production.")
    else:
        require(evidence, "cite evidence that the operation works on this source, or mark a feasibility test")
    lines += [f"Method evidence: {file_pin(path)}" for path in evidence]
    if bound and role == "implementation":
        lines.append("Return the operation you actually performed, the tools you used and the reopened artifact. "
                     "If you cannot perform the stated operation on this source, stop before production and report it.")
    return lines


def dispatch(state, row, version, base, workerRevision, workerDigest, payload, caller=None, method=None, *, disclose):
    """row, version, base, workerRevision, workerDigest, payload (delegate options with research/implementation role), optional caller, method ({operation, evidence: [paths], feasibility}; required for implementation once a workflow is bound)"""
    brief = current_brief(state, row, version)
    require(brief["approval"] and nonempty(base), "record approval and name the base first")
    require("task" not in payload, "the ledger builds the task from the endorsed brief")
    role = payload.get("role")
    require(role in ("research", "implementation"), "use research or implementation (including previews)")
    inputs = digest(json.dumps([base, workerRevision, workerDigest, payload, method], sort_keys=True))
    for send in state["sends"].values():
        if (send.get("briefRow") == row and send["brief"]["version"] == version and not send.get("replacement")
                and "inputs" in send):
            # A retry replays the saved packet, even if a pinned file has changed since.
            require(not send.get("withdrawal"), "dispatch withdrawn; obtain a newly agreed brief")
            require(send["inputs"] == inputs, "dispatch already recorded with different arguments")
            if pending(send):
                current_route(send["payload"])
            return send
    worker = Path(__file__).absolute().with_name("WORKER.md")
    require(nonempty(workerRevision) and hashlib.sha256(worker.read_bytes()).hexdigest() == workerDigest,
            "installed worker contract does not match the supplied profile pins")
    task = [brief["text"], f"Read {worker} at source revision {workerRevision}. Verify SHA-256 {workerDigest}.",
            f"Original base or reference revision: {base}", *method_lines(state, role, method)]
    decisions = disclose()
    if decisions:
        task.append(decisions)
    payload = payload.copy()
    target = dict(payload.get("target", {}))
    target.setdefault("providerInstanceId", "codex")
    target.setdefault("model", WORKER_MODEL)
    current_route({"target": target})
    options = target.setdefault("options", {"reasoningEffort": WORKER_EFFORT})
    if isinstance(options, list):
        efforts = [option["value"] for option in options if option["id"] == "reasoningEffort"]
        require(efforts in (["high"], ["xhigh"]), "use high or xhigh reasoning effort")
    else:
        require(isinstance(options, dict) and options.get("reasoningEffort") in ("high", "xhigh"),
                "use high or xhigh reasoning effort")
    payload["target"] = target
    if role == "implementation":
        require(payload.setdefault("isolation", "worktree") == "worktree", "use an isolated worktree")
        task.append(GOAL_REQUEST)
    payload["task"] = "\n\n".join(task)
    for send in state["sends"].values():
        if send.get("briefRow") == row and send["brief"]["version"] == version and not send.get("replacement"):
            require(not send.get("withdrawal"), "dispatch withdrawn; obtain a newly agreed brief")
            payload.setdefault("clientRequestId", send["payload"]["clientRequestId"])
            require(send["base"] == base and send["payload"] == payload,
                    "dispatch already recorded with different arguments")
            return send
    bound = bool(state.get("workflows", {}).get("paths")) and role == "implementation"
    send = make_send(state, "delegate-task", caller, payload, briefRow=row, brief=brief, base=base, inputs=inputs,
                     boundMethod=bound)
    state["rows"][row].update(verdict="dispatch pending", nextActor="planner", nextAction="reconcile dispatch",
                              sendId=send["payload"]["clientRequestId"])
    return send


def return_report(state, taskId, report, held):
    """A production return under a bound workflow is reviewable only with what was done, how, and the reopened result."""
    if taskId is None or not any(send.get("boundMethod") and (send.get("receipt") or {}).get("taskId") == taskId
                                 for send in state["sends"].values()):
        return None
    if (isinstance(report, dict) and nonempty(report.get("operation")) and isinstance(report.get("tools"), list)
            and report["tools"] and all(nonempty(tool) for tool in report["tools"]) and nonempty(report.get("artifact"))):
        artifact = Path(report["artifact"])
        require(artifact.is_absolute() and artifact.exists(), "the reopened artifact must exist at an absolute path")
        return dict(report, artifact=file_pin(report["artifact"]) if artifact.is_file() else str(artifact))
    require(held is True, "bound production return lacks its operation, tools or reopened artifact; "
                          "record it with held: true")
    return "held"


def record(state, rows, taskId=None, resultId=None, itemId=None, report=None, held=False, *, disclose):
    """rows (map of outcome IDs to full rows), plus either taskId + resultId or an original decision/checkpoint itemId; for a production return under a bound workflow, report ({operation, tools: [...], artifact: absolute path}) or held: true"""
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
    checked = return_report(state, taskId, report, held)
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
            payload = action["payload"].copy()
            decisions = disclose(payload["threadId"])
            worker = any(send["operation"] == "delegate-task"
                         and (send["receipt"] or {}).get("childThreadId") == payload["threadId"]
                         for send in state["sends"].values())
            additions = [decisions] if decisions else []
            if decisions or worker:
                for path in state.get("workflows", {}).get("paths", []):
                    try:
                        additions.append(f"Applicable workflow: {file_pin(path)}")
                    except OSError:
                        additions.append(f"Workflow source unavailable: {path}. Recover its current location before using it.")
            if additions:
                payload["message"] = "\n\n".join([payload["message"], *additions])
            send = make_send(state, "thread-send", action.get("caller"), payload,
                             outcome=row_id, event=key, after=after)
            row["sendId"] = send["payload"]["clientRequestId"]
        if checked == "held":
            row.update(verdict="held at review: " + row["verdict"], nextActor="planner",
                       nextAction="obtain the performed operation, tools and reopened artifact before review")
        elif checked:
            row["returnReport"] = checked
        snapshot[row_id] = row
    state["events"][event_key] = snapshot
    state["rows"].update(snapshot)
    return snapshot


def receipt_caller(operation, request, identifier):
    """Decode only the outside of a delegated task ID before checking its command parts."""
    if operation == "delegate-task":
        prefix = "node:delegated-task:"
        if not identifier.startswith(prefix):
            return None
        command = identifier[len(prefix):]
        if not command.startswith("command:"):
            command = unquote(command)
        parts = command.split(":")
        kind = "command"
    else:
        parts = identifier.split(":")
        kind = "message"
    if (len(parts) == 5 and parts[:2] == [kind, "mcp"] and parts[2] and parts[3] == operation
            and parts[4] == quote(request, safe="~()*!.'-")):
        return unquote(parts[2])
    return None


def acknowledge(state, request, receipt):
    """request, receipt (T3's delegate_task or t3_thread_send response)"""
    send = state["sends"][request]
    require(pending(send) or send["receipt"], "send has already been retired")
    if send["operation"] == "delegate-task":
        identity = ("taskId", "childThreadId")
    else:
        require(receipt.get("threadId") == send["payload"]["threadId"], "wrong target thread")
        identity = ("messageId", "threadId")
    require_text(receipt, *identity)
    caller = receipt_caller(send["operation"], request, receipt[identity[0]])
    require(caller is not None, "receipt does not match this operation and clientRequestId")
    if send["receipt"]:
        require(all(receipt[k] == send["receipt"][k] for k in identity), "conflicting receipt")
        # A recovered projection can precede the original response with its wake instruction.
        receipt = {**receipt, **send["receipt"]}

    send["caller"] = caller
    send["receipt"] = receipt
    row = state["rows"][send.get("briefRow") or send["outcome"]]
    # A later return or owner decision may already have advanced this row.
    if row.get("sendId") == request:
        for key in ("taskId", "childThreadId", "messageId", "runId", "next", "completionWake"):
            if key in receipt:
                row["handles"][key] = receipt[key]
        after = send.get("after", {"nextActor": "worker", "nextAction": "return assigned outcome"})
        row.update(nextActor=after["nextActor"], nextAction=after["nextAction"])
        if send["operation"] == "delegate-task":
            row["verdict"] = "commissioned"
    return receipt


def find_receipt(db, state, send, request):
    """Search the whole local parent-task or target-message projection, across caller namespaces."""
    if send["operation"] == "delegate-task":
        records = db.execute("""
            SELECT subagent_id, child_thread_id, json_extract(payload_json, '$.completionWake')
            FROM orchestration_v2_projection_subagents
            WHERE thread_id = ? AND origin = 'app_owned'
        """, (state["thread"],))
        fields = ("taskId", "childThreadId", "completionWake")
    else:
        records = db.execute("""
            SELECT m.message_id, m.thread_id, m.run_id, json_extract(r.payload_json, '$.delegatedTaskId')
            FROM orchestration_v2_projection_messages m
            LEFT JOIN orchestration_v2_projection_runs r ON r.run_id = m.run_id AND r.thread_id = m.thread_id
            WHERE m.thread_id = ? AND m.message_id LIKE 'message:mcp:%'
              AND json_extract(m.payload_json, '$.senderThreadId') = ?
        """, (send["payload"]["threadId"], state["thread"]))
        fields = ("messageId", "threadId", "runId", "taskId")
    found = None
    for record in records:
        if receipt_caller(send["operation"], request, record[0]) is not None:
            require(found is None, "multiple T3 receipts match this request; reconcile the competing sends")
            found = {key: value for key, value in zip(fields, record) if value is not None}
    return found


def reconcile(state, db, request, caller=None, drainProof=None):
    """request, optional current caller. Returns receipt or payload. A proven caller change needs drainProof for a fresh ID."""
    old = state["sends"][request]
    if old["receipt"]:
        return {"receipt": old["receipt"]}
    require(pending(old), "send is already resolved")
    receipt = find_receipt(db, state, old, request)
    if receipt:
        return {"receipt": acknowledge(state, request, receipt)}
    if old["operation"] == "delegate-task":
        current_route(old["payload"])
    if "briefRow" in old:
        current_brief(state, old["briefRow"], old["brief"]["version"])
    require(caller is None or nonempty(caller), "omit the caller namespace when unknown")
    if not caller or not old["caller"] or old["caller"] == caller:
        if caller:
            old["caller"] = caller
        return {"payload": old["payload"]}

    require(nonempty(drainProof), "caller changed; verify original caller drain before a fresh send")
    payload = old["payload"].copy()
    del payload["clientRequestId"]
    context = {k: old[k] for k in ("briefRow", "brief", "base", "boundMethod", "inputs", "outcome", "event", "after") if k in old}
    new = make_send(state, old["operation"], caller, payload, **context)
    old.update(replacement=new["payload"]["clientRequestId"], nonacceptanceProof=drainProof)
    row = state["rows"][old.get("briefRow") or old["outcome"]]
    if row.get("sendId") == request:
        row["sendId"] = old["replacement"]
    return {"payload": new["payload"]}


def withdraw_absent(state, db, request, proof, authority):
    """request, definitive nonacceptance proof, original authority withdrawing this send"""
    send = state["sends"][request]
    require(pending(send) and nonempty(proof) and nonempty(authority),
            "withdrawal requires the pending command, nonacceptance proof and changed authority")
    require(find_receipt(db, state, send, request) is None, "send was accepted; reconcile its receipt")
    send["withdrawal"] = dict(proof=proof, authority=authority)
    row = state["rows"][send.get("briefRow") or send["outcome"]]
    if row.get("sendId") == request:
        row.update(verdict="withdrawn", nextActor="none", nextAction="none", authority=authority)
    return send["withdrawal"]


OPERATIONS = {fn.__name__: fn for fn in
              (display, approve, assign, bind_workflow, dispatch, record, reconcile, acknowledge, withdraw_absent)}


def run(home, thread, operation, data, expected_revision=None):
    require(nonempty(thread), "T3CODE_THREAD_ID is required")
    def disclose(recipient=None):
        if not (Path(home) / "workflow-support/registry.json").is_file():
            return ""
        helper = Path(home) / "claude-architect/.claude/skills/t3-openspec-architect/scripts/workflow_support.py"
        args = [sys.executable, "-I", str(helper), "context", "--thread", thread]
        if recipient:
            args.extend(["--recipient", recipient])
        result = subprocess.run(args, capture_output=True, timeout=15, env={**os.environ, "T3CODE_HOME": str(home)})
        require(result.returncode == 0, result.stderr.decode(errors="replace").strip())
        return result.stdout.decode("utf-8").strip()

    path = Path(home) / "astra-planner" / "threads" / digest(thread) / "outcomes.json"
    if operation in ("show", "status", "handover"):
        state = read(path, thread)
        if operation == "show":
            decisions = disclose()
            return {**state, "currentWorkflowDecisions": decisions} if decisions else state
        if operation == "status":
            return [{k: row[k] for k in ("subject", "verdict", "nextActor", "nextAction")} for row in state["rows"].values()]
        outstanding = [key for key, send in state["sends"].items() if pending(send)]
        require(not outstanding, f"unresolved sends keep the incumbent responsible: {outstanding}")
        return {"sendsDrainedAtRevision": state["revision"]}
    with write_lock(path.parent):
        state = read(path, thread)
        require(expected_revision is None or state["revision"] == expected_revision, "ledger changed; reread it")
        before = deepcopy(state)
        if operation in ("approve", "assign", "reconcile", "withdraw_absent"):
            database = (Path(home) / "userdata/statev2.sqlite").absolute().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(database, uri=True)) as db:
                result = OPERATIONS[operation](state, db, **data)
        elif operation in ("dispatch", "record"):
            result = OPERATIONS[operation](state, **data, disclose=disclose)
        else:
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
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"ledger: {exc}\n")


if __name__ == "__main__":
    main()
