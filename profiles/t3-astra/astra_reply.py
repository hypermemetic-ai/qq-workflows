"""Write one owner-facing reply in the parent thread's separate Astra writer session."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import UUID

BRIEF = Path(__file__).resolve().with_name("astra-reply.md")
MODEL = "gpt-6.2-sol"  # owner, 7 Dec 2026: Astra traffic runs on Sol at extra-high effort
EFFORT = "xhigh"
MAX_MESSAGES = 12
MAX_CHARS = 24_000
SCOPE = ("pending_question", "approval", "revision")
PACKET_HELP = """Supply a UTF-8 JSON object on stdin, for example:
{
  "thread_id": "the T3 parent ID", "provider_instance": "codex", "run_id": "r1",
  "draft": "The owner approved the still at revision 2.",
  "pending_question": null,
  "approval": {"itemId": "m1", "scope": "still only", "revision": "2"},
  "revision": "2", "ledger_revision": "17",
  "messages": [{"position": 5, "itemId": "m1", "sourceThreadId": "the T3 parent ID",
    "visibility": "local", "type": "user_message", "createdBy": "user",
    "creationSource": "mobile", "updatedAt": "2026-12-03T12:00:00Z", "text": "Still only."}],
  "cursor": {"position": 5, "itemId": "m1"},
  "records": {"pose": {"source": "frame.png", "speaker": "planner",
    "revision": "2", "text": "I inspected the bent elbow in this still."}}
}

Match thread_id to T3CODE_THREAD_ID and provider_instance to the selected codex or
codexComp instance. Supply run_id and all three scope fields, using null when
absent. ledger_revision is optional. records is the current map of relevant
attributed decisions, obligations and evidence (default {}). Omission removes a
previous record. Each record needs source, speaker, revision and text.

Read the structured T3 messages view in position order. Page truncated items by
item ID and nextTextOffset until complete. Include source, speaker, visibility,
updatedAt and senderThreadId when present. Exclude reasoning and tool transcripts.
For a new session, supply recent messages and any older relevant original as a
record. For a resume include the last accepted message as an overlap, all later
messages (including the planner's closing note), and enough preceding messages
for a bounded recovery seed. Full snapshots work too. Set cursor to the last
eligible message's position and itemId, or null for an empty conversation. For
a history outage send messages:null and cursor:null. Recheck authority at source.
Seeds contain at most 12 complete recent messages within 24,000 text characters.

Prints JSON with reply, draft_path, usage (per turn), accepted_cursor, session,
mode, codex_home, elapsed_seconds and delta_bytes (actual UTF-8 model input).
On failure, stderr identifies the saved draft. Retry the packet once history or
the provider is available. Run on infer1 under qq-job -- python3 -I -B and on
Windows with the working venv's python.exe -I -B.
"""


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def runtime(home, instance_id):
    if instance_id not in ("codex", "codexComp"):
        raise ValueError("select the thread's codex or codexComp instance")
    settings = json.loads((home / "userdata/settings.json").read_text(encoding="utf-8-sig"))
    instance = settings["providerInstances"][instance_id]
    config = instance.get("config", {})
    if instance.get("driver", "codex") != "codex" or instance.get("enabled") is False:
        raise ValueError("selected Codex instance unavailable")
    if config.get("setupMode") == "managed":
        raise ValueError("selected instance requires the T3 managed token broker")
    configured_home = (config.get("shadowHomePath") or "").strip() or (config.get("homePath") or "").strip()
    search_path = os.environ.get("PATH", os.defpath)
    for variable in instance.get("environment", []):
        name = variable["name"]
        if name == "PATH" or (name == "CODEX_HOME" and not configured_home):
            if variable.get("secret") or variable.get("valueRedacted"):
                raise ValueError(f"instance {name} unavailable")
            if name == "PATH":
                search_path = variable["value"]
            else:
                configured_home = variable["value"].strip()
    codex_home = Path(configured_home or "~/.codex").expanduser().resolve()
    # T3 launchArgs include the planner gate. This separate exec owns its brief.
    binary = (config.get("binaryPath") or "codex").strip() or "codex"
    executable = shutil.which(os.path.expanduser(binary), path=search_path)
    if not executable:
        raise FileNotFoundError(f"Codex executable not found: {binary}")
    executable = os.path.abspath(executable)
    command = [executable]
    if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".ps1"}:
        folder = Path(executable).parent
        package = folder / "node_modules/@openai/codex"
        native = list(package.glob("node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe"))
        if len(native) == 1:
            command = [str(native[0])]
        else:
            node = folder / "node.exe"
            command = [str(node) if node.is_file() else shutil.which("node.exe", path=search_path) or "node.exe",
                       str(package / "bin/codex.js")]
    return command, dict(os.environ, CODEX_HOME=str(codex_home), PATH=search_path)


@contextlib.contextmanager
def exclusive(folder):
    with (folder / "lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def replace_file(path, data):
    # The draft is saved even when another invocation holds the session lock.
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def invoke(command, env, folder, session, data, before_input):
    output = folder / "last-reply.txt"
    output.unlink(missing_ok=True)
    args = [*command, "-a", "never", "exec", "--ignore-user-config", "--skip-git-repo-check",
            "--sandbox", "read-only", "--json", "--model", MODEL, "-o", str(output),
            "-c", f'model_reasoning_effort="{EFFORT}"', "-c", 'web_search="disabled"',
            "-c", "project_doc_max_bytes=0", "-c", "include_environment_context=false",
            "-c", "include_collaboration_mode_instructions=false",
            "-c", "model_instructions_file=" + json.dumps(str(BRIEF), ensure_ascii=False)]
    for feature in ("apps", "plugins", "hooks", "shell_tool", "unified_exec", "multi_agent", "multi_agent_v2",
                    "computer_use", "browser_use", "in_app_browser", "image_generation", "goals"):
        args.extend(["--disable", feature])
    if session:
        args.extend(["resume", session])
    with subprocess.Popen([*args, "-"], cwd=folder, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            before_input()
            stdout, stderr = proc.communicate(data, timeout=180)
        except BaseException:
            proc.kill()
            proc.communicate()
            raise
    if proc.returncode:
        raise RuntimeError("Codex failed: " + stderr.decode(errors="replace").strip()[-1200:])
    events = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    started = [event["thread_id"] for event in events if event["type"] == "thread.started"]
    completed = [event for event in events if event["type"] == "turn.completed"]
    if len(started) != 1 or len(completed) != 1:
        raise ValueError("Codex did not report one session and completed turn")
    session_id = str(UUID(started[0]))
    if session and session_id != session:
        raise RuntimeError("Codex resumed a different session")
    reply = output.read_text(encoding="utf-8").strip()
    if not reply:
        raise RuntimeError("Codex returned an empty reply")
    usage = completed[0]["usage"]
    if not isinstance(usage, dict) or not all(type(total) is int and total >= 0 for total in usage.values()):
        raise ValueError("Codex returned invalid token usage")
    return session_id, reply, usage


def message_cursor(message):
    return {key: message[key] for key in ("position", "itemId")}


def visible_messages(packet):
    supplied = packet["messages"]
    if supplied is None:
        if packet["cursor"] is not None:
            raise ValueError("use a null cursor for a history outage")
        return None
    if not isinstance(supplied, list):
        raise ValueError("messages must be an array or null")
    messages = []
    for row in supplied:
        if row["type"] not in ("user_message", "assistant_message") or row["createdBy"] == "system":
            continue
        if row.get("textTruncated") or row.get("nextTextOffset") is not None:
            raise ValueError(f"page the complete text of {row['itemId']} before advancing the cursor")
        if row["visibility"] == "local" and row["sourceThreadId"] != packet["thread_id"]:
            raise ValueError("local message belongs to a different thread")
        message = {key: row[key] for key in ("position", "itemId", "sourceThreadId", "visibility",
                                              "type", "createdBy", "creationSource", "updatedAt", "text")}
        if "senderThreadId" in row:
            message["senderThreadId"] = row["senderThreadId"]
        if (type(row["position"]) is not int or row["position"] < 0
                or not isinstance(row["text"], str) or not row["itemId"]):
            raise ValueError("invalid message position, itemId or text")
        if messages and row["position"] <= messages[-1]["position"]:
            raise ValueError("message positions must increase")
        messages.append(message)
    expected = message_cursor(messages[-1]) if messages else None
    if packet["cursor"] != expected:
        raise ValueError("cursor does not match the last complete message")
    return messages


def seed(messages):
    chars = 0
    start = len(messages)
    for row in reversed(messages[-MAX_MESSAGES:]):
        chars += len(row["text"])
        if chars > MAX_CHARS:
            break
        start -= 1
    return messages[start:]


def history_delta(previous, current):
    """Check every position in the intersection, including insertions and deletions."""
    if not previous:
        return 0
    if not current:
        return None
    start = max(previous[0][0], current[0][0])
    end = previous[-1][0]
    overlap = [row for row in current if row[0] <= end]
    if start > end or [row for row in overlap if row[0] >= start] != [
            row for row in previous if row[0] >= start]:
        return None
    return len(overlap)


def review(home, thread, folder, packet, reseed=False):
    if packet["thread_id"] != thread:
        raise ValueError("packet belongs to a different thread")
    draft = packet["draft"]
    if not isinstance(draft, str) or not draft.strip():
        raise ValueError("supply a nonempty draft")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "state.json"
    source = folder / (digest(draft.encode("utf-8")) + ".txt")
    if not source.exists():
        replace_file(source, draft.encode("utf-8"))
    try:
        with exclusive(folder):
            state = json.loads(path.read_bytes()) if path.exists() else {}
            return write_reply(home, folder, path, source, packet, state, reseed)
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"{exc} (draft saved at {source})") from exc


def write_reply(home, folder, path, source, packet, state, reseed):
    scope = {key: packet[key] for key in SCOPE}
    approval = scope["approval"]
    if approval is not None and (not isinstance(approval, dict)
            or not all(approval.get(key) for key in ("itemId", "scope", "revision"))):
        raise ValueError("approval needs its owner itemId, scope and revision")
    records = packet.get("records", {})
    if not isinstance(records, dict):
        raise ValueError("records must be an object")
    for record in records.values():
        if not isinstance(record, dict) or not all(key in record for key in ("source", "speaker", "revision", "text")):
            raise ValueError("each record needs source, speaker, revision and text")
    hashes = {name: digest(encode(record)) for name, record in records.items()}
    messages = visible_messages(packet)
    # None means no successful history read yet. [] is a verified empty history.
    overlap = state.get("overlap")
    accepted = state.get("cursor")
    session = state.get("session") if not reseed and not state.get("uncertain") else None
    if session:
        try:
            session = str(UUID(str(session)))
        except ValueError:
            session = None
    additions = []
    status = None
    if messages is None:
        status = "Current conversation unavailable. Recheck any owner authority at source."
        if not session and overlap is not None:
            raise ValueError("recovery needs a recent conversation window")
    else:
        current = [[row["position"], digest(encode(row))] for row in messages]
        offset = history_delta(overlap, current) if session else None
        if offset is None:
            session = None
        if session and overlap is not None:
            additions = messages[offset:]
        else:
            additions = seed(messages)
            if len(additions) < len(messages):
                status = "Bounded history seed. Earlier or oversized messages omitted."
        overlap, accepted = current, packet["cursor"]

    ledger_revision = packet.get("ledger_revision")
    key = digest(encode([packet["run_id"], packet["provider_instance"], source.name, scope,
                         ledger_revision, hashes, overlap, accepted, messages is None]))
    if session and key == state.get("key"):
        return state["result"]
    command, env = runtime(home, packet["provider_instance"])
    old_hashes = state.get("records", {}) if session else {}
    changes = {name: record for name, record in records.items() if hashes[name] != old_hashes.get(name)}
    changes.update({name: None for name in old_hashes.keys() - hashes.keys()})
    payload = {**scope, "ledger_revision": ledger_revision, "records": changes,
               "new_messages": additions, "draft": packet["draft"]}
    if status:
        payload["context_status"] = status
    data = encode(payload)

    def before_input():
        # Popen succeeded. An interrupted append can no longer be safely replayed.
        if session:
            replace_file(path, encode({**state, "uncertain": True}))

    started = time.monotonic()
    session_id, reply, usage = invoke(command, env, folder, session, data, before_input)
    baseline = state["usage"] if session else {}
    turn_usage = {name: total - baseline.get(name, 0) for name, total in usage.items()}
    if any(value < 0 for value in turn_usage.values()):
        raise ValueError("Codex cumulative usage regressed")
    result = {"reply": reply, "draft_path": str(source), "usage": turn_usage,
              "accepted_cursor": accepted, "session": session_id, "codex_home": env["CODEX_HOME"],
              "mode": "resume" if session else "seed", "delta_bytes": len(data),
              "elapsed_seconds": round(time.monotonic() - started, 3)}
    replace_file(path, encode({"session": session_id, "cursor": accepted, "overlap": overlap,
                               "ledger_revision": ledger_revision, "records": hashes, "key": key,
                               "result": result, "usage": usage}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=PACKET_HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reseed", action="store_true", help="Force one fresh bounded seed.")
    args = parser.parse_args()
    thread = os.environ.get("T3CODE_THREAD_ID")
    if not thread:
        parser.error("missing T3CODE_THREAD_ID")
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").resolve()
    folder = home / "astra-planner/threads" / digest(thread.encode("utf-8")) / "writer"
    packet = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    print(json.dumps(review(home, thread, folder, packet, args.reseed)))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        sys.exit(f"Astra reply unavailable: {error}")
