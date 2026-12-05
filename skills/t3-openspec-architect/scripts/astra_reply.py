"""Return Astra's reply as JSON. One local Codex conversation per T3 parent thread."""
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
from uuid import UUID

BRIEF = Path(__file__).resolve().parents[1] / "references" / "astra-reply.md"


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def codex_command(t3_home):
    settings = json.loads((t3_home / "userdata/settings.json").read_text(encoding="utf-8-sig"))
    instance = settings["providerInstances"]["codex"]
    if instance.get("enabled") is False:
        raise ValueError("The Codex provider is disabled")
    # Sign in as the account T3 runs this provider on: an account-specific home
    # keeps its own auth.json and links the rest to the shared Codex home.
    account_home = (instance["config"].get("shadowHomePath") or "").strip()
    if account_home:
        os.environ["CODEX_HOME"] = str(Path(account_home).expanduser())
    binary = instance["config"].get("binaryPath") or shutil.which("codex")
    if not binary:
        raise ValueError("Codex executable not found")
    if os.name == "nt" and Path(binary).suffix.lower() in {".cmd", ".ps1"}:
        folder = Path(binary).parent
        package = folder / "node_modules/@openai/codex"
        native = list(package.glob("node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe"))
        if len(native) == 1:
            return [str(native[0])]
        return [str(folder / "node.exe"), str(package / "bin/codex.js")]
    return [binary]


def conversation(t3_home, thread):
    executable = shutil.which("t3.cmd" if os.name == "nt" else "t3") or str(Path.home() / ".local/bin/t3")
    proc = subprocess.run([executable, "thread", "show", "--base-dir", str(t3_home),
                           "--json", "--messages", "30", thread], capture_output=True, timeout=45)
    proc.check_returncode()
    result = json.loads(proc.stdout)
    if result["thread"]["threadId"] != thread:
        raise ValueError("T3 returned a different conversation")
    return result


@contextlib.contextmanager
def exclusive(folder):
    # OS locks disappear if the caller or host stops mid-turn.
    with (folder / "lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def write_state(path, state):
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def invoke(command, cwd, session, payload):
    output = cwd / "last-reply.txt"
    output.unlink(missing_ok=True)
    args = [*command, "-a", "never", "exec", "--ignore-user-config", "--skip-git-repo-check",
            "--sandbox", "read-only", "--json", "--model", "gpt-6.2-astra", "-o", str(output),
            "-c", 'model_reasoning_effort="medium"', "-c", 'web_search="disabled"',
            "-c", "project_doc_max_bytes=0", "-c", "include_environment_context=false",
            "-c", "include_collaboration_mode_instructions=false",
            "-c", "model_instructions_file=" + json.dumps(str(BRIEF), ensure_ascii=False)]
    for feature in ("apps", "plugins", "hooks", "shell_tool", "multi_agent", "multi_agent_v2"):
        args.extend(["--disable", feature])
    if session:
        args.extend(["resume", str(UUID(session))])
    # User text goes through stdin even on Windows.
    proc = subprocess.run([*args, "-"], input=json.dumps(payload, ensure_ascii=False).encode(),
                          cwd=cwd, capture_output=True, timeout=180)
    if proc.returncode:
        raise RuntimeError("Codex failed: " + proc.stderr.decode(errors="replace").strip()[-1200:])
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    started = next(e for e in events if e["type"] == "thread.started")
    session_id = str(UUID(started["thread_id"]))
    completed = next(e for e in reversed(events) if e["type"] == "turn.completed")
    if session and session != session_id:
        raise RuntimeError("Codex resumed a different session")
    reply = output.read_text(encoding="utf-8").strip()
    if not reply:
        raise RuntimeError("Codex returned an empty reply")
    return session_id, reply, completed.get("usage", {})


def save_draft(folder, draft):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    source = folder / (digest(draft) + ".txt")
    if not source.is_file():
        fd, name = tempfile.mkstemp(dir=folder)
        temp = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(draft.encode("utf-8"))
            temp.replace(source)
        finally:
            temp.unlink(missing_ok=True)
    return source


def review(folder, snapshot, architect, draft, command, decisions="", *, saved_draft=None):
    source = saved_draft or save_draft(folder, draft)
    path = folder / "state.json"
    with exclusive(folder):
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        messages = snapshot["messages"] if snapshot else []
        hashes = [digest(json.dumps(m, sort_keys=True)) for m in messages]
        run = snapshot["thread"].get("latestRunId") if snapshot else None
        key = digest(json.dumps([run, architect, draft, hashes, decisions, digest(BRIEF.read_text(encoding="utf-8"))]))
        if snapshot is not None and state.get("key") == key:
            return state["result"]

        previous = state.get("history", [])
        overlap = min(len(previous), len(hashes))
        while overlap and previous[-overlap:] != hashes[:overlap]:
            overlap -= 1
        session = state.get("session")
        # A rolled-back or divergent conversation gets a fresh, bounded seed.
        if previous and hashes and not overlap:
            session = None
        new = messages[overlap:] if session else messages
        additions = []
        for message in new:
            text = message["text"]
            if session and message["role"] == "assistant" and state.get("result", {}).get("reply"):
                prior_reply = state["result"]["reply"]
                text = text.replace(prior_reply, "[Astra’s preceding reply]", 1)
            additions.append({"role": message["role"], "text": text[:20000]})
        payload = {"architect": architect, "new_messages": additions, "draft": draft}
        payload["current_workflow_decisions"] = decisions
        payload["response_format"] = 'Return a JSON object with exactly one string field: "check" or "reply".'
        if snapshot is None:
            payload["context_status"] = "Current conversation unavailable"
        # After an interrupted append the session may already contain this draft.
        # Leave an unbound state so a retry can reconstruct it from the parent.
        write_state(path, {})
        session, reply, usage = invoke(command, folder, session, payload)
        answer = json.loads(reply)
        if (not isinstance(answer, dict) or set(answer) not in ({"check"}, {"reply"})
                or not all(isinstance(v, str) and v.strip() for v in answer.values())):
            raise ValueError("Expected one nonempty check or owner reply")
        # exec reports cumulative usage on resume, including the earlier turns.
        baseline = state.get("usage", {}) if session == state.get("session") else {}
        turn_usage = {k: v - baseline.get(k, 0) for k, v in usage.items()}
        result = {**answer, "draft_path": str(source), "usage": turn_usage}
        write_state(path, {"session": session, "history": hashes if snapshot else previous,
                           "key": key, "result": result, "usage": usage})
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("architect", nargs="?", default="Architect", help="optional attribution for existing callers")
    args = parser.parse_args()
    thread = os.environ.get("T3CODE_THREAD_ID")
    if not thread:
        parser.error("Run inside the parent T3 thread (T3CODE_THREAD_ID is missing)")
    draft = sys.stdin.buffer.read().decode("utf-8-sig").strip()
    if not draft:
        parser.error("Supply the draft on stdin")
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").resolve()
    folder = home / "astra-replies" / digest(thread)
    source = save_draft(folder, draft)
    try:
        try:
            snapshot = conversation(home, thread)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            snapshot = None
        helper = Path(__file__).with_name("workflow_support.py")
        context = subprocess.run([sys.executable, "-I", str(helper), "context", "--thread", thread],
                                 check=True, capture_output=True, timeout=15)
        decisions = context.stdout.decode("utf-8").strip()
        result = review(folder, snapshot, args.architect, draft, codex_command(home), decisions, saved_draft=source)
        print(json.dumps(result))
    except (OSError, RuntimeError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{error}\nDraft saved at {source}. Retry in this turn. "
                           "Report a persistent failure privately to QQ Workflows.") from error


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as e:
        sys.exit(f"Astra reply unavailable: {e}")
