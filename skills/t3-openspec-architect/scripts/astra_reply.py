"""Private advice for project architects and the existing Claude reply writer."""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import http.client
import importlib.util
import json
import math
import re
import os
import sqlite3
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

# The advisor is asked for 1600 characters; some models run longer, and a
# dropped case loses the incident, so the reporter accepts more than it asks.
FINDING_LIMIT = 4000

# Refresh from the owner timeline after a long run of architect drafts. Finish
# the current decision first, so a private challenge retains its context.
DRAFT_REFRESH_CHARS = 32000
RESULT_KINDS = ("reply", "check", "reconsider", "ask_owner", "proceed", "ready")

# The most recent owner messages sent whole when an advisor session starts;
# anything earlier arrives only as word-matched excerpts. Busy seats' last
# three days of owner messages measured under 105000 characters together.
OWNER_WINDOW_CHARS = 120000

BRIEF = Path(__file__).resolve().parents[1] / "references" / "astra-reply.md"
ADVICE = BRIEF.with_name("art-advisor.md")

MODEL = "gpt-6.3-astra"
EFFORT = "high"
ADVISOR = {"model": "claude-fable-5-2", "effort": "high"}
ASTRA = {"model": MODEL, "effort": EFFORT}


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def local_object(path):
    # Only absence selects the default. Reject malformed files and duplicate keys.
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    pairs = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=tuple)
    if not isinstance(pairs, tuple) or len(dict(pairs)) != len(pairs):
        raise ValueError(f"Expected a JSON object with unique keys in {path}")
    return dict(pairs)


def codex_command(t3_home, *, allow_override=True):
    # An owner-local replacement for Codex, e.g. a bridge to an API grant when the
    # subscriptions are spent: a JSON list naming a program that accepts the same
    # `exec` arguments and prints the same events.
    override = t3_home / "astra-reply/command.json"
    if allow_override and override.exists():
        command = json.loads(override.read_text(encoding="utf-8"))
        if not (isinstance(command, list) and command and all(isinstance(x, str) and x for x in command)):
            raise ValueError("astra-reply/command.json must be a nonempty list of strings")
        return command
    settings = json.loads((t3_home / "userdata/settings.json").read_text(encoding="utf-8-sig"))
    instance = settings["providerInstances"]["codex"]
    if instance.get("enabled") is False:
        raise ValueError("The Codex provider is disabled")
    # Sign in as the account T3 runs this provider on: an account-specific home
    # keeps its own auth.json and links the rest to the shared Codex home. A
    # provider without one can name its Codex home directly.
    config = instance["config"]
    account_home = (config.get("shadowHomePath") or config.get("homePath") or "").strip()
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


def owner_answer(db, thread, key, at):
    """Recover the answer separately. A resolved request does not identify its author."""
    request = key.removeprefix("async-answer:")
    row = db.execute("""
        SELECT json_extract(i.payload_json, '$.questionAnswer')
        FROM orchestration_v2_projection_runtime_requests r
        JOIN orchestration_v2_projection_turn_items i
          ON i.node_id=r.node_id AND i.thread_id=r.thread_id
        WHERE r.thread_id=? AND r.runtime_request_id=? AND r.kind='user_input'
          AND r.status='resolved' AND json_extract(r.payload_json, '$.responseCapability.type')='message'
          AND i.type='user_input_request' AND i.status='completed'
          AND json_extract(i.payload_json, '$.questionAnswer.requestId')=r.runtime_request_id
        """, (thread, request)).fetchone()
    if not row:
        return
    record = json.loads(row[0])
    questions, answers = [], []
    for number, question in record.get("questionTextById", {}).items():
        answer = record.get("answers", {}).get(number)
        if isinstance(answer, list) and all(isinstance(a, str) for a in answer):
            answer = ", ".join(answer)
        if isinstance(answer, str) and answer.strip() and isinstance(question, str):
            questions.append(question)
            answers.append(answer.strip())
    if answers:
        return {"id": key, "at": at, "text": "\n\n".join(answers),
                "via": "T3 question response (sender not recorded)",
                "preceding_assistant_text": "\n\n".join(questions)}


def conversation(t3_home, thread):
    """Direct chat and question responses, excluding confirmed peer replies."""
    # CLI thread send can resolve a question as a server-authored user message.
    # Bind a verified correction to the precise answer. Never filter by wording.
    try:
        peers = json.loads((t3_home / "workflow-support/peer-answers.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        peers = {}
    uri = (t3_home / "userdata/statev2.sqlite").resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.execute("BEGIN")
        latest = db.execute("""
            SELECT run_id FROM orchestration_v2_projection_runs
            WHERE thread_id=? ORDER BY ordinal DESC LIMIT 1
        """, (thread,)).fetchone()
        active = db.execute("""
            SELECT run_id FROM orchestration_v2_projection_runs
            WHERE thread_id=? AND status='running' LIMIT 2
        """, (thread,)).fetchall()
        rows = db.execute("""
            SELECT m.message_id, m.created_at, json_extract(m.payload_json, '$.text'),
                   json_extract(m.payload_json, '$.creationSource')
            FROM orchestration_v2_projection_messages m
            LEFT JOIN orchestration_v2_projection_turn_items i
              ON i.thread_id=m.thread_id AND i.turn_item_id='turn-item:message:' || m.message_id
            WHERE m.thread_id=? AND m.role='user' AND (i.type IS NULL OR i.type='user_message')
              AND json_extract(m.payload_json, '$.createdBy')='user'
              AND (json_extract(m.payload_json, '$.creationSource') IN ('mobile','web')
                   OR (json_extract(m.payload_json, '$.creationSource')='server'
                       AND m.message_id GLOB 'async-answer:*'))
              AND json_extract(m.payload_json, '$.senderThreadId') IS NULL
              AND json_extract(i.payload_json, '$.senderThreadId') IS NULL
              AND json_extract(i.payload_json, '$.scheduledTaskId') IS NULL
              AND json_extract(m.payload_json, '$.scheduledTaskId') IS NULL
            ORDER BY m.created_at, m.message_id
        """, (thread,))
        messages = []
        for key, at, body, source in rows:
            if source == "server":
                answer = owner_answer(db, thread, key, at)
                receipt = peers.get(key, {})
                if answer and not (receipt.get("thread") == thread and receipt.get("sender")
                                   and receipt.get("sha256") == digest(answer["text"])):
                    messages.append(answer)
                continue
            if not isinstance(body, str) or not body.strip():
                continue
            message = {"id": key, "at": at, "text": body}
            if len(body) <= 120:
                # A short "yes" can answer a concrete question. Inspect only the
                # last published response since the previous owner message.
                prior = db.execute("""
                    SELECT json_extract(payload_json, '$.text')
                    FROM orchestration_v2_projection_messages
                    WHERE thread_id=? AND created_at>? AND created_at<? AND role='assistant'
                      AND json_extract(payload_json, '$.creationSource')='provider'
                      AND json_extract(payload_json, '$.createdBy')='agent'
                    ORDER BY created_at DESC, message_id DESC LIMIT 1
                """, (thread, messages[-1]["at"] if messages else "", at)).fetchone()
                if prior and isinstance(prior[0], str) and "?" in prior[0][-900:]:
                    message["preceding_assistant_text"] = prior[0][-900:]
            messages.append(message)
    return {"thread": {"latestRunId": latest[0] if latest else None,
                       "activeRunId": active[0][0] if len(active) == 1 else None}, "messages": messages}


def excerpt(message, limit, focus=None):
    text = message["text"]
    if len(text) > limit:
        if focus:
            words = list(re.finditer(r"[^\W_]{3,}", text.casefold()))
            match = max(words, key=lambda w: focus.get(w.group(), 0), default=None)
        else:
            match = None
        if match and focus.get(match.group(), 0) > 0:
            start = max(0, min(match.start() - limit // 3, len(text) - limit))
            text = text[start:start + limit]
        else:
            half = (limit - 32) // 2
            text = text[:half] + "\n[excerpt omitted]\n" + text[-half:]
    result = {"at": message["at"], "text": text}
    for field in ("preceding_assistant_text", "via"):
        if field in message:
            result[field] = message[field]
    return result


def terms(text):
    return set(re.findall(r"[^\W_]{3,}", text.casefold()))


def owner_context(messages, start, draft, recent_recall, held=None):
    # The whole owner timeline is searchable. A long idle interval, a busy worker
    # or an old decision becoming relevant again must not be a 30-message cutoff.
    # The advisor is told it holds every owner message from `first` on, so each
    # goes whole. One the remaining budget cannot hold starts the window after
    # it and goes with the excerpts, which the advisor treats as partial.
    recent = []
    budget = OWNER_WINDOW_CHARS
    first = len(messages)
    cut = None
    for index in range(len(messages) - 1, start - 1, -1):
        if len(messages[index]["text"]) > budget:
            cut = messages[index]
            break
        recent.append(excerpt(messages[index], budget))
        first = index
        budget -= len(messages[index]["text"])
        if budget < 256:
            break
    recent.reverse()
    # Recall from beyond the incremental packet. Prefer rare shared terms; keep
    # the original substantive request. A resumed session already holds
    # everything from `held` on in full.
    older = messages[:min(first - (cut is not None), len(messages) if held is None else held)]
    query = terms(draft) | terms(" ".join(m["text"] for m in messages[-2:]))
    hits = [terms(m["text"] + " " + m.get("preceding_assistant_text", "")) & query for m in older]
    counts = {}
    for words in hits:
        for word in words:
            counts[word] = counts.get(word, 0) + 1
    weights = {word: math.log((len(older) + 1) / count) for word, count in counts.items()}
    ranked = sorted(range(len(older)), key=lambda i: (
        sum(weights[w] for w in sorted(hits[i])), i), reverse=True)
    chosen = {i for i in ranked[:6] if hits[i]}
    opening = next((i for i, m in enumerate(older) if len(m["text"].strip()) >= 40), None)
    if opening is not None:
        chosen.add(opening)
    selected = [older[i] for i in sorted(chosen)]
    recall = [excerpt(m, 1800, weights) for m in selected if m["id"] not in recent_recall]
    if cut is not None:
        selected.append(cut)
        if cut["id"] not in recent_recall:
            recall.append(excerpt(cut, max(budget, 1800), weights))
    return recent, recall, [m["id"] for m in selected], first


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


class AdvisorStateDenied(RuntimeError):
    """The local outbox already has the incident. No model was called."""


def read_state(path, reporter, snapshot, source):
    # Called under the usual thread lock. A denied read must never look like
    # a new session: the file can contain findings still awaiting delivery.
    notice = path.with_suffix(".denied")
    for attempt in range(2):
        try:
            raw = path.read_text(encoding="utf-8")
            state = json.loads(raw)
            break
        except FileNotFoundError:
            state = {}
            break
        except PermissionError as exc:
            if not reporter or not reporter.advice_only or reporter.local_only:
                raise
            if not attempt:
                time.sleep(0.1)
                continue
            if not notice.exists():
                reporter.enqueue(dict(
                    run=snapshot["thread"].get("activeRunId"), draft_path=str(source),
                    advisor="Helper", topic="Advisor state access denied",
                    finding="Access to state.json was denied twice before consultation. "
                            "No advice or completion verdict was produced. Any pending findings "
                            "in that file remained unread."))
                notice.touch()
            raise AdvisorStateDenied(
                f"Cannot read {path}. Workflows report queued. No advice or completion verdict. "
                f"Draft saved at {source}. Continue authorized work and retry after repair.") from exc
    if notice.exists():
        notice.unlink()
    return state


def failure(proc):
    """Codex reports a refused turn, such as a spent account, as a JSON event on stdout."""
    reasons = []
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        error = event if event.get("type") == "error" else event.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            reasons.append(error["message"].strip())
    reasons.append(proc.stderr.decode(errors="replace").strip())
    text = "\n".join(dict.fromkeys(reason for reason in reasons if reason))
    return text[-1200:] or f"exit status {proc.returncode} with no message"


INVISIBLE = dict.fromkeys(map(ord, "\u200b\u2060\ufeff"))


class FableExhausted(RuntimeError):
    pass


class ResumeUnsupported(RuntimeError):
    """The CLI rejected thread/resume before a turn was started."""


def exhausted(accounts):
    """The router tries subscriptions and Fable-enabled overflow before refusing."""
    limited = False
    for a in accounts:
        if a["authType"] == "apiKey" and a["allowFable"] is False:
            continue
        if a["state"] == "dead":
            continue
        if a["authType"] == "oauth" and a["fable"]["full"] is True:
            limited = True
        elif a["available"] is False and a["state"] == "capped":
            limited = True
        elif a["available"] is False and a["state"] == "cooldown" and (
                (a.get("credit") or {}).get("exhausted") is True or any(
                    (a.get(k, {}).get("utilization") or 0) >= 1 and (a[k].get("resetInMs") or 0) > 0
                    for k in ("fiveHour", "sevenDay"))):
            # The router also uses cooldown for overload. Require actual exhaustion.
            limited = True
        else:
            return False
    return limited


def check_refusal(detail):
    # A single plan's refusal, a transport failure or a bad reply is insufficient.
    if not re.search(r"rate.limit|usage limit|credit balance exhausted|no Claude Router account is available|\b429\b",
                     detail, re.I):
        return
    conn = http.client.HTTPConnection("127.0.0.1", 8787, timeout=2)
    try:
        conn.request("GET", "/status")
        reply = conn.getresponse()
        if reply.status == 200 and exhausted(json.load(reply)["accounts"]):
            raise FableExhausted("Router has exhausted Fable routes")
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    finally:
        conn.close()


def fable_advice(cwd, session, payload):
    """One isolated, tool-free routed conversation per architect. No implicit fallback."""
    router = Path.home() / ".local/bin" / ("claude-router.exe" if os.name == "nt" else "claude-router")
    config = cwd / "fable"
    config.mkdir(mode=0o700, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE_", "ANTHROPIC_", "CODEX_", "OPENAI_")) and k != "CLAUDECODE"}
    env.update(CLAUDE_CONFIG_DIR=str(config), CLAUDE_CODE_DISABLE_CLAUDE_MDS="1",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_ROUTER_ADVISOR="off")
    sid = str(UUID(session) if session else uuid4())
    args = [str(router), "-p", "--model", ADVISOR["model"], "--effort", ADVISOR["effort"],
            "--output-format", "json", "--tools", "", "--strict-mcp-config",
            "--disable-slash-commands", "--setting-sources", "", "--system-prompt-file", str(ADVICE),
            "--resume" if session else "--session-id", sid]
    proc = subprocess.run(args, cwd=cwd, env=env, input=json.dumps(payload, ensure_ascii=False).encode(),
                          capture_output=True, timeout=420)
    if proc.returncode:
        detail = (proc.stdout + proc.stderr).decode(errors="replace")[-2000:]
        check_refusal(detail)
        raise RuntimeError("Fable failed: " + failure(proc))
    result = json.loads(proc.stdout)
    models = result.get("modelUsage") or {}
    if result.get("is_error"):
        check_refusal(str(result.get("result", "")))
    if result.get("is_error") or result.get("subtype") != "success" or result.get("session_id") != sid:
        raise RuntimeError("Fable did not complete the requested advisor session")
    if set(models) != {ADVISOR["model"]}:
        raise RuntimeError(f"Expected Fable advisor, received {list(models)}")
    text = result["result"].strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    return sid, fenced[1] if fenced else text, {}


def invoke(command, cwd, session, payload, *, brief=None, fallback=False):
    if brief == ADVICE and not fallback:
        return fable_advice(cwd, session, payload)
    output = cwd / "last-reply.txt"
    output.unlink(missing_ok=True)
    args = [*command, "-a", "never", "exec", "--ignore-user-config", "--skip-git-repo-check",
            "--sandbox", "read-only", "--json", "--model", MODEL, "-o", str(output),
            "-c", f'model_reasoning_effort="{EFFORT}"', "-c", 'web_search="disabled"',
            "-c", "project_doc_max_bytes=0", "-c", "include_environment_context=false",
            "-c", "include_collaboration_mode_instructions=false",
            "-c", "model_instructions_file=" + json.dumps(str(brief or BRIEF), ensure_ascii=False)]
    for feature in ("apps", "plugins", "hooks", "shell_tool", "multi_agent", "multi_agent_v2"):
        args.extend(["--disable", feature])
    if session:
        args.extend(["resume", str(UUID(session))])
    # User text goes through stdin even on Windows.
    proc = subprocess.run([*args, "-"], input=json.dumps(payload, ensure_ascii=False).encode(),
                          cwd=cwd, capture_output=True, timeout=420)
    if proc.returncode:
        if (brief == ADVICE and fallback and session and proc.returncode == 1 and not proc.stdout
                and proc.stderr.strip() == b"Error: thread/resume: thread/resume failed: "
                                            b"list_turns is not supported yet (code -32601)"):
            raise ResumeUnsupported(failure(proc))
        raise RuntimeError("Codex failed: " + failure(proc))
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    started = next(e for e in events if e["type"] == "thread.started")
    session_id = str(UUID(started["thread_id"]))
    completed = next(e for e in reversed(events) if e["type"] == "turn.completed")
    if session and session != session_id:
        raise RuntimeError("Codex resumed a different session")
    # A zero-width space inside a link target breaks the link without showing.
    reply = output.read_text(encoding="utf-8").translate(INVISIBLE).strip()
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


def sibling(name):
    path = Path(__file__).with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def projected_goal(db, thread):
    """Only the current provider's goal. Its status says nothing about owner acceptance."""
    row = db.execute("""
        SELECT json_type(p.payload_json, '$.goal'), json_extract(p.payload_json, '$.goal.status'),
               json_extract(p.payload_json, '$.goal.objective')
          FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
            ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
         WHERE t.thread_id=? AND p.provider_instance_id=t.provider_instance_id
    """, (thread,)).fetchone()
    if row and row[0] == "null":
        return {"status": "none"}
    if not row or row[1] not in ("active", "complete", "blocked", "paused", "usage_limited", "budget_limited"):
        return {"status": "unknown"}
    goal = {"status": row[1]}
    if row[1] == "active" and isinstance(row[2], str):
        # Keep the endpoint, which often comes last. Leave past objectives out.
        goal["objective"] = row[2] if len(row[2]) <= 1200 else row[2][:600] + " … " + row[2][-590:]
    return goal


def verify_pi_turn(home, thread, snapshot):
    """An in-flight Pi answer belongs only to its original native session and run."""
    if "QQ_PI_SESSION_FILE" not in os.environ:
        return
    source = os.environ["QQ_PI_SESSION_FILE"]
    turn = snapshot["thread"] if snapshot else {}
    run = turn.get("activeRunId")
    if not source or not run or run != turn.get("latestRunId"):
        raise RuntimeError("Pi advice requires a current run.")
    support = sibling("workflow_support")
    with support.database(home) as db:
        db.execute("BEGIN")
        row = support.active_parent(db, thread, source, {})
        current = db.execute("""
            SELECT run_id, status FROM orchestration_v2_projection_runs
             WHERE thread_id=? ORDER BY ordinal DESC LIMIT 1
        """, (thread,)).fetchone()
        if row and (row[0] != "piWorkflows" or row[2] != support.WORKFLOWS_PROJECT):
            config = support.registry(home)
            profile = config.get('architectProfile', {})
            if (not ((row[0] or '').startswith('piProject-') or row[0] == 'piWorkflows')
                    or support.architect_binding(home, db, thread, source, profile)[0] != 'advice'
                    or not db.execute('''SELECT 1 FROM orchestration_v2_projection_runs r
                        JOIN orchestration_v2_projection_threads t ON r.thread_id=t.thread_id
                        WHERE r.run_id=? AND t.thread_id=? AND r.provider_thread_id=t.active_provider_thread_id
                          AND r.provider_instance_id=t.provider_instance_id''', (run, thread)).fetchone()):
                row = None
    if not row or row[3] != source or current != (run, "running"):
        raise RuntimeError("The requesting Pi session or run was superseded.")


class CaseReporter:
    """The advisor can submit text only to this host's registered private route."""
    def __init__(self, home, thread, *, advice_only=False, lead_title=None, goal=None,
                 needs_writer=False, local_only=False):
        self.home = home
        self.thread = thread
        self.advice_only = advice_only
        self.needs_writer = needs_writer
        self.local_only = local_only
        self.lead_title = lead_title
        self.goal = goal
        self.history = []
        self.draft_checks = []
        self.decision_cards = []
        self.reports = sibling("advisor_reports")

    @classmethod
    def for_parent(cls, home, thread):
        support = sibling("workflow_support")
        config = support.registry(home)
        if not config.get("architectProfile"):
            return None
        inbox = config["inbox"]["threadId"] == thread
        if inbox and not config["architectProfile"].get("projectAdvisors"):
            return None
        title = None
        goal = None
        with support.database(home) as db:
            db.execute("BEGIN")
            role, passages = support.architect_binding(home, db, thread, None, config["architectProfile"])
            if not passages:
                return None
            advice = role in ("advice", "advised-writer")
            if advice:
                goal = projected_goal(db, thread)
                row = db.execute("""SELECT json_extract(payload_json, '$.title'), provider_instance_id
                                      FROM orchestration_v2_projection_threads WHERE thread_id=?""",
                                 (thread,)).fetchone()
                if row and isinstance(row[0], str):
                    title = row[0].strip()
                project_pi = row and ((row[1] or '').startswith('piProject-') or (row[1] == 'piWorkflows' and not inbox))
        reporter = cls(home, thread, advice_only=advice, lead_title=title, goal=goal,
                       needs_writer=role == "advised-writer", local_only=inbox)
        if advice:
            if thread in config.get("seats", {}):
                reporter.decision_cards = config.get("decisionCards", {}).get(thread, [])
            for source in config.get("seats", {}).get(thread, []):
                if source.get("draftCheck") is True or source.get("draftCheck") == "advisorOnly":
                    try:
                        reporter.draft_checks.append(support.passage(source, body_only=True))
                    except (OSError, ValueError, KeyError) as exc:
                        if project_pi:
                            raise ValueError('Required project draft check unavailable') from exc
                        print(f"Draft check unavailable: {exc}", file=sys.stderr)
        return reporter

    @property
    def direct_advice(self):
        path = self.home / "astra-reply/advisor.json"
        config = local_object(path)
        if config is not None and config != ASTRA:
            raise ValueError(f"{path} must specify exactly {json.dumps(ASTRA)}")
        return config is not None

    def recent(self):
        return self.reports.recent(self.home, self.thread)

    def observe(self):
        self.history = self.reports.observe_goal(self.home, self.thread, self.goal)

    def enqueue(self, report):
        self.reports.enqueue(self.home, self.thread, report["run"], report["draft_path"],
                             report["topic"], report["finding"], advisor=report.get("advisor", "Astra"))


def queue_findings(path, state, reporter):
    # Commit the reply and the finding together first. A failed queue write can
    # be retried without rerunning Astra or withholding a good reply.
    if reporter and state.get("pending_findings"):
        while state["pending_findings"]:
            try:
                reporter.enqueue(state["pending_findings"][0])
            except (OSError, sqlite3.Error, ValueError) as exc:
                print(f"Advisor finding retained for delivery: {exc}", file=sys.stderr)
                return
            state["pending_findings"].pop(0)
        write_state(path, state)


def recover_findings(home):
    """Drain a committed finding even if the writer exited before queuing it."""
    for path in (home / "astra-replies").glob("*/state.json"):
        try:
            if not json.loads(path.read_text(encoding="utf-8")).get("pending_findings"):
                continue
            with exclusive(path.parent):
                state = json.loads(path.read_text(encoding="utf-8"))
                thread = state.get("source_thread")
                if thread and digest(thread) == path.parent.name and state.get("pending_findings"):
                    queue_findings(path, state, CaseReporter(home, thread))
        except (OSError, ValueError, sqlite3.Error) as exc:
            print(f"Deferred advisor finding recovery for {path.parent.name}: {exc}", file=sys.stderr)


def owner_notes(home, thread, *, finish=False):
    """The seat's open owner notes for this thread, or None. A read failure adds nothing."""
    try:
        return sibling("owner_notes").advisor_notes(home, thread, finish=finish)
    except Exception:  # noqa: BLE001 - an unreadable list must never fail the reply
        return None


def seat_workers(home, thread):
    """(notices for workers the record says have stopped, lines for those running now); None for an empty
    side. A read failure adds nothing."""
    try:
        watch = sibling("worker_watch")
        now = datetime.now(timezone.utc)
        with sibling("workflow_support").database(home) as db:
            found = watch.workers(db, thread, now, watch.RECENT_HOURS)
        stopped = [watch.notice(item) for item in found if item["trouble"]]
        running = []
        for item in found:
            if item["trouble"] or item["run"] not in watch.LIVE or not item["task_started"]:
                continue
            minutes = int((now - watch.moment(item["task_started"])).total_seconds() // 60)
            running.append(f"{item['title']}: running since {watch.stamp(item['task_started'])}, "
                           f"{minutes // 60} h {minutes % 60} min")
        return stopped or None, running or None
    except Exception:  # noqa: BLE001 - an unreadable record must never fail the reply
        return None, None


def stopped_workers(home, thread):
    return seat_workers(home, thread)[0]


def arrived_since(home, thread, snapshot, *, checking_finish=False):
    """Owner messages that came in after the snapshot the writer worked from, or None. The seat sees
    them beside the reply, which was written without them."""
    if snapshot is None:
        return None
    try:
        seen = {m["id"] for m in snapshot["messages"]}
        current = conversation(home, thread)
        late = [{"at": m["at"], "text": m["text"][:600], **({"via": m["via"]} if "via" in m else {})}
                for m in current["messages"] if m["id"] not in seen]
        if checking_finish and not late and current != snapshot:
            raise ValueError("Owner history or run changed.")
        return late or None
    except Exception as exc:  # Ordinary replies can proceed without this notice.
        if checking_finish:
            raise RuntimeError("Recheck owner input before recording completion.") from exc
        return None


# A seat deep in a long turn counts time forward by feel and stamps events
# ahead of the clock. Only times that cannot be a quotation of another day are
# named: one with a letter for a digit, or one a little after now that carries
# today's date or none. A time given to the minute may be the present minute
# rounded up, so it counts as ahead only once it is more than a minute ahead.
# A time written as a plan ("by 06:00Z", "planned for 06:00Z") is not a stamp.
# The zone may follow after a space or as UTC ("10:4x Z", "10:40 UTC").
AHEAD_MINUTES = 45
PLANNED_RE = re.compile(r"\b(?:by|until|till|before|due|ETA|planned for|scheduled for|expected (?:at|by)"
                        r"|next \w+ at|again at|resumes? at)\s+(?:about\s+|around\s+|~)?$", re.IGNORECASE)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
TIME_RE = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2}|\d[xX]|[xX]{2})(?::(\d{2}))?\s?(?:Z|UTC)\b")
DATE_FORMS = (re.compile(r"(?:\d{4}-)?\b(\d{1,2})-(\d{2})(?![\d.])"),  # 2026-12-04, 12-04
              re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\b"),       # 4 Dec
              re.compile(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})\b"))    # Dec 4


def written_date(text):
    """The last date written in text, as (month, day), or None."""
    found = []
    for form, (first, second) in zip(DATE_FORMS, ((1, 2), (2, 1), (1, 2))):
        for match in form.finditer(text):
            month, day = match.group(first), match.group(second)
            if month.isdecimal():
                month = int(month)
            elif month.lower() in MONTHS:
                month = MONTHS.index(month.lower()) + 1
            else:
                continue  # a number and a word, not a date
            if 1 <= month <= 12 and 1 <= int(day) <= 31:
                found.append((match.end(), (month, int(day))))
    return max(found)[1] if found else None


def unreached_times(draft, now):
    """Clock times in a draft that the clock has not reached, or that leave a digit open."""
    found = []
    for match in TIME_RE.finditer(draft):
        hour, minute = int(match.group(1)), match.group(2)
        if hour > 23:
            continue
        written = written_date(draft[max(0, match.start() - 24):match.start()])
        if written and written != (now.month, now.day):
            continue  # another day's time
        if not minute.isdecimal():
            reason = "a digit left open"
        else:
            second = match.group(3)
            ahead = (hour * 3600 + int(minute) * 60 + int(second or 0)
                     - now.hour * 3600 - now.minute * 60 - now.second) % 86400
            if int(minute) > 59 or not (0 if second else 60) < ahead <= AHEAD_MINUTES * 60:
                continue
            if PLANNED_RE.search(draft[max(0, match.start() - 32):match.start()]):
                continue
            reason = "later than now"
        if (match.group(0), reason) not in found:
            found.append((match.group(0), reason))
    return found[:6]


# Of those, a claim that the architect's own work had finished (a window that
# ends ahead, or a past-tense report of it), or a clock the draft gives as the
# present, goes back before the advisor reads it: a check that ends after the
# draft was sent cannot support a decision. A time with a digit left open counts
# once even its earliest reading is ahead, and so does a time something is
# said to have happened at. Quotations, plans and other prose pass with the
# clock line alone.
REPORTED_RE = re.compile(r"\b(?:said|says|wrote|writes|your|their|reported|labelled|labeled|stamped)\s+(?:~|about\s+)?$",
                         re.IGNORECASE)
UNTIL_RE = re.compile(r"\b(?:to|through|after|from)\s+(?:~|about\s+|around\s+)?$", re.IGNORECASE)
RANGE_END_RE = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?Z?\s*[–-]\s*$")
DONE_RE = re.compile(r"\b(?:checked|verified|read|reviewed|finished|completed|done|ran|sent|started|merged|landed"
                     r"|delivered|measured|built|tested|dispatched|launched|clock|as of|it is)\b", re.IGNORECASE)
FUTURE_RE = re.compile(r"\b(?:will|'ll|going to|plan|planned|expect|expected|due|scheduled|next)\b", re.IGNORECASE)
# "Owner at ~13:45Z", "summary at 13:45Z": a time something happened at, unless the sentence is about the future.
AT_RE = re.compile(r"\bat\s+(?:~\s*|about\s+|around\s+)?$", re.IGNORECASE)


def held_times(draft, now, finished_only=True):
    """Stamps the clock has not reached. In a reply draft, finished work and the clock count; in a worker
    instruction (finished_only=False), any time not written as a plan or quoted does."""
    found = dict(unreached_times(draft, now))
    held = []
    for match in TIME_RE.finditer(draft):
        if match.group(0) not in found or match.group(0) in held:
            continue
        if found[match.group(0)] != "later than now":
            earliest = int(match.group(1)) * 3600 + int(re.sub("[xX]", "0", match.group(2))) * 60
            if not 60 < (earliest - now.hour * 3600 - now.minute * 60 - now.second) % 86400 <= AHEAD_MINUTES * 60:
                continue
            if PLANNED_RE.search(draft[max(0, match.start() - 32):match.start()]):
                continue
        line = draft[draft.rfind("\n", 0, match.start()) + 1:match.start()]
        if line.count('"') % 2 or line.rfind("“") > line.rfind("”") or REPORTED_RE.search(line[-24:]):
            continue  # a quotation, or a time someone else gave
        if not finished_only and UNTIL_RE.search(line[-16:]):
            continue  # how long something will run
        sentence = re.split(r"[.;!?]\s", line)[-1][-60:]
        if RANGE_END_RE.search(line[-16:]) or (not FUTURE_RE.search(sentence)
                                              and (not finished_only or DONE_RE.search(sentence)
                                                   or AT_RE.search(line[-12:]))):
            held.append(match.group(0))
    return held


def clock_line(found, now):
    line = f"It is {now:%H:%M}Z, {now.day} {now:%b}."
    if found:
        line += " In your draft: " + "; ".join(f"{text} ({reason})" for text, reason in found) + "."
    return line


def review(folder, snapshot, architect, draft, command, **options):
    reporter = options.get("reporter")
    opted_in = reporter and reporter.advice_only and reporter.direct_advice is True
    if not opted_in:
        try:
            return _review(folder, snapshot, architect, draft, command, **options)
        except FableExhausted:
            pass
    # The direct advisor uses the active account. Keep the writer's environment separate.
    previous = os.environ.get("CODEX_HOME")
    try:
        direct = codex_command(reporter.home, allow_override=False)
        options.update(fallback=True, opted_in=opted_in)
        try:
            return _review(folder, snapshot, architect, draft, direct, **options)
        except ResumeUnsupported:
            # The interrupted call left no bound session. Rebuild from the lead once.
            return _review(folder, snapshot, architect, draft, direct, **options)
    finally:
        if previous is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = previous


def prior_draft(folder, result):
    # Only a content-addressed draft from this thread can accompany a handoff.
    path = Path(result.get("draft_path") or "")
    if path.parent != folder or not re.fullmatch(r"[0-9a-f]{64}\.txt", path.name):
        return None
    try:
        if path.is_symlink() or not path.is_file():
            return None
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        return None
    if digest(text) == path.stem:
        return excerpt({"at": None, "text": text}, DRAFT_REFRESH_CHARS)["text"]


def handoff_context(folder, thread):
    path = folder / "handoff.json"
    note = local_object(path)
    if note is None:
        return None
    context = note.get("context")
    if (set(note) != {"thread", "context"} or note["thread"] != thread
            or not isinstance(context, str) or not context.strip() or len(context) > 4000):
        raise ValueError(f"Invalid advisor handoff for this thread in {path}")
    return context


FINISH_DECISION = (
    "The lead proposes to stop here. What did the owner ask to have resolved? "
    "Check earlier concerns still in scope against the whole result, including anything held fixed. "
    "Distinguish an owner's choice from a temporary control. Later decisions take precedence. "
    "An active goal, passing checks and work since your last objection do not settle that question. "
    "When appearance matters, which version was reviewed and which will the owner see? "
    "To say ready, cite what the lead or reviewer saw in the whole outgoing result at viewing size, "
    "against the intended look and earlier strengths at risk. A render, design intent or passing "
    "test alone cannot supply that observation. If it is missing, use reconsider and name the "
    "comparison that would settle it. Judge other work in the same draft separately. "
    "If the lead narrowed the outcome or left a material concern unaccounted for, "
    "identify it and what would resolve it. Respect an explicitly limited assignment. "
    "Use ready only with a short reason the evidence justifies ending the work.")


QUEUE_DECISION = (
    " For a workflow backlog assignment, check the live queue against the owner's scope. "
    "Reconsider stopping at a batch boundary while older work can proceed. "
    "Check what is running, blocked or explicitly paused. An unrelated owner request "
    "can finish independently.")


WORK_DECISION = (
    " Check the private work record against the result. Treat quotes as history. Distinguish discussion "
    "from commitments and respect pauses. For an unaccounted request or correction, use reconsider and "
    "name the next action. Ready acknowledges the reviewed input without closing any work.")


def checked_finish(result, reporter, session, work, late):
    """A cached verdict must still match the reviewed range at the point of acknowledgement."""
    if late:
        reason = "Check the new owner input before finishing."
    elif work["active"]:
        reason = "Check " + ", ".join(work["active"]) + " and record the outcome or blocker before finishing."
    elif work["partial"]:
        reason = "Incomplete review. Use work_programme.py show review and reconcile the outstanding input."
    else:
        try:
            sibling("work_programme").execute(reporter.home, reporter.thread, session, "finish", body=work)
            return result
        except (OSError, sqlite3.Error, ValueError, KeyError):
            reason = "The work record changed or was unavailable. Verify the current turn and review again."
    held = {k: v for k, v in result.items() if k != "ready"}
    return finish_response({**held, "reconsider": reason}, reporter.goal)


def finish_question(payload, messages):
    payload["mode"] = "proposed completion"
    # A resumed conversation usually has no new owner text. Put the owner's
    # own words next to the proposed substitution for the original brief.
    if messages and not payload["owner_messages"]:
        payload["latest_owner_message_again"] = excerpt(messages[-1], 2400)
    payload["decision"] = FINISH_DECISION


def finish_response(result, goal):
    """Return the decision to the lead without changing or caching the advisor's words."""
    if "reconsider" not in result and "check" not in result:
        return result
    decision = {
        "before_stopping": (
            "If the owner's concern still stands, continue and verify the repair. "
            "Disclosing a miss leaves it open. If you disagree, record what in the outgoing "
            "result answers the objection. A review covers only what was seen. "
            "Respect a pause, blocker or owner decision.")
    }
    if goal and goal.get("status") == "active" and goal.get("objective"):
        decision["objective"] = goal["objective"]
    return {**result, "lead_decision": decision}


def _review(folder, snapshot, architect, draft, command, *, consult=False, saved_draft=None, reporter=None,
            notes=None, workers=None, running=None, fallback=False, opted_in=False, wording_only=False, finish=False,
            work=None):
    advice = reporter is not None and reporter.advice_only is True
    if finish and (not advice or snapshot is None or wording_only):
        raise ValueError("Completion advice requires a project architect and owner history.")
    if advice and reporter.lead_title:
        # A plan can be right for one lead and out of scope for another.
        architect = reporter.lead_title
    brief = ADVICE if advice else BRIEF
    consult = consult or advice
    source = saved_draft or save_draft(folder, draft)
    path = folder / "state.json"
    with exclusive(folder):
        state = read_state(path, reporter, snapshot, source)
        answered_at = state.get("answered_at") or (path.stat().st_mtime if state.get("result") else None)
        queue_findings(path, state, reporter)
        messages = snapshot["messages"] if snapshot else []
        hashes = [digest(json.dumps(m, sort_keys=True)) for m in messages]
        run = snapshot["thread"].get("latestRunId") if snapshot else None
        brief_hash = digest(brief.read_text(encoding="utf-8"))
        # A resumed advisor can otherwise keep enforcing a superseded decision.
        checks = reporter.draft_checks if advice else []
        evidence = ""
        if advice and reporter.decision_cards:
            last = messages[-1] if messages else {}
            select = sibling("workflow_support").decision_evidence
            evidence = select(reporter.decision_cards, draft, last.get("text", "")) or select(
                reporter.decision_cards, last.get("text", ""), last.get("preceding_assistant_text", ""))
        if checks:
            brief_hash = digest(json.dumps([brief_hash, checks]))
        if snapshot is None:
            notes = None
        context = [run, architect, draft, hashes, consult, wording_only, brief_hash, snapshot is not None,
                   reporter is not None, notes, workers]
        switching = False
        if advice:
            # Vary the answer cache without resetting an advisor's conversation on each topic.
            if evidence:
                context.append(evidence)
            provider = ASTRA if fallback else ADVISOR
            # A previous ready verdict answered the question in force at the time.
            context.extend([provider, reporter.goal, reporter.history, FINISH_DECISION if finish else False])
            if finish and reporter.local_only:
                queue = sibling("workflow_support").queue_summary(reporter.home, reporter.thread)
                context.extend([QUEUE_DECISION, queue])
                if work:
                    context.extend([WORK_DECISION, work])
            if state.get("source_thread") != reporter.thread or state.get("advisor") not in (ADVISOR, ASTRA):
                state = {"pending_findings": state.get("pending_findings", [])}
            switching = state.get("advisor") != provider
        key = digest(json.dumps(context))
        if not switching and snapshot is not None and state.get("key") == key:
            return state["result"]

        previous = state.get("owner_history", [])
        session = state.get("session") if "owner_history" in state else None
        # Discard the mixed-message legacy context, or a session whose transcript
        # was edited or rolled back. A temporary read failure cannot assert intent.
        last_result = state.get("result", {})
        settled = any(k in last_result for k in ("reply", "proceed", "ready"))
        history_changed = hashes[:len(previous)] != previous
        if (switching or snapshot is None or state.get("brief_hash") != brief_hash or history_changed
                or (settled and state.get("draft_chars", 0) >= DRAFT_REFRESH_CHARS)):
            session = None
        remembered = state.get("recall", []) if session else []
        start = len(previous) if session else 0
        recent, older, recall, first = owner_context(messages, start, draft, remembered,
                                                     state.get("whole_from") if session else None)
        # The session holds every owner message whole from whole_from on. A
        # resumed packet cut short by the budget leaves a gap, so the point moves
        # forward. A session begun when long messages were cut has no such point
        # before this packet.
        history_from = state.get("whole_from", first) if session and first <= start else first
        recall = remembered + [i for i in recall if i not in remembered]
        draft_chars = (state.get("draft_chars", 0) if session else 0) + len(draft)
        payload = {"architect": architect, "owner_messages": recent, "earlier_owner_excerpts": older,
                   "draft": draft, "mode": "private consultation" if consult else "write owner reply",
                   # Without the present, the owner's last message reads as current however old it is.
                   "now": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if checks:
            payload["standing_checks_for_this_draft"] = checks
        if evidence:
            payload["decision_evidence"] = evidence
        if snapshot is not None:
            if advice:
                payload["lead_goal_at_last_sync"] = reporter.goal
                if reporter.history and (not session or state.get("goal_history") != reporter.history):
                    payload["prior_goal_observations"] = reporter.history
            earlier = messages[:history_from]
            payload["owner_history"] = {
                "complete_from": messages[history_from]["at"] if history_from < len(messages) else None,
                "earlier_messages": len(earlier),
                "earlier_excerpts_given": len({m["id"] for m in earlier} & set(recall))}
            if notes is not None:
                payload["open_owner_notes"] = notes["notes"]
                if notes["left_out"]:
                    payload["open_owner_notes_left_out"] = notes["left_out"]
        else:
            payload["context_status"] = "Owner history unavailable; use only attributed evidence in the draft."
        if workers:
            # Named for what it is: the writer has no brief sentence for it.
            payload["workers_the_record_shows_stopped_unknown_to_the_seat"] = workers
        if running:
            payload["workers_this_seat_has_running_now"] = running
        # A new session has not seen its last answer, and a correction often
        # names it ("the reply just written"): carry it across the refresh.
        last_answer = {k: v for k, v in last_result.items() if k in RESULT_KINDS}
        compatible_history = snapshot is not None and "owner_history" in state and not history_changed
        handoff = None
        if opted_in and compatible_history:
            if state.get("advisor") == ADVISOR:
                handoff = handoff_context(folder, reporter.thread)
            elif session or (not state.get("session") and state.get("brief_hash") == brief_hash):
                # Keep the note for an interrupted resume. Ordinary refreshes retire it.
                handoff = state.get("handoff")
            if handoff and session is None:
                payload["prior_advisor_context"] = handoff
        compatible = (compatible_history and last_answer and answered_at is not None
                      and state.get("brief_hash") == brief_hash)
        if session is None and compatible and (not switching or not settled):
            prior = {"at": datetime.fromtimestamp(answered_at, timezone.utc).isoformat(timespec="seconds"),
                     **last_answer}
            if advice and not settled:
                prior["draft"] = prior_draft(folder, last_result)
            if switching:
                payload["unresolved_from_previous_advisor"] = {"advisor": state["advisor"], **prior}
            else:
                payload["your_last_answer_before_this_session"] = prior
        unreached = unreached_times(draft, datetime.now(timezone.utc))
        if unreached:
            # Named for what it is, like the worker lists above.
            payload["draft_times_later_than_now_or_with_a_digit_left_open"] = [text for text, _ in unreached]
        allowed = {"check", "reconsider", "ask_owner", "proceed" if consult else "reply"}
        if finish:
            finish_question(payload, messages)
            if reporter.local_only:
                payload["workflow_queue"] = queue
                payload["decision"] += QUEUE_DECISION
                if work:
                    payload["private_work_record"] = work["context"]
                    payload["decision"] += WORK_DECISION
            allowed.remove("proceed")
            allowed.add("ready")
        if wording_only:
            payload["mode"] = "wording only"
            allowed = {"reply"}
        if (any("via" in m for m in recent + older)
                or "via" in payload.get("latest_owner_message_again", {})):
            payload["question_responses"] = (
                "A peer message can close a T3 question. Check that the reply answers it "
                "before relying on a choice. Keep settled decisions.")
        fields = ", ".join(sorted(allowed))
        topics = state.get("report_topics", []) if session else []
        if reporter:
            payload["response_format"] = (
                f"Return one JSON object with exactly one primary string field from {fields}."
                " Optional workflow_case object with two strings, topic (short stable incident name) "
                "and finding (up to 1600 characters). Both case fields give incident evidence only. "
                "Keep proposed fixes, checks and rules out of both.")
            recent_topics = []
            try:
                recent_topics = reporter.recent()[:8]
            except (OSError, sqlite3.Error, ValueError):
                pass
            if advice:
                recent_topics += [item["topic"] for item in state.get("pending_findings", [])]
                recent_topics += state.get("report_topics", [])
            recent_topics = list(dict.fromkeys(recent_topics))[:8]
            new_topics = [topic for topic in recent_topics if topic not in topics]
            if new_topics:
                payload["recent_case_topics"] = new_topics
            topics = recent_topics
        else:
            payload["response_format"] = "Return one JSON string field: " + fields
        # After an interrupted append the session may already contain this draft.
        # Leave an unbound state so a retry can reconstruct it from the parent.
        pending = state.get("pending_findings", [])
        origin = reporter.thread if reporter else state.get("source_thread")
        retry = {"pending_findings": pending, "source_thread": origin}
        if advice:
            retry.update(advisor=state.get("advisor"), report_topics=topics)
            if compatible_history:
                retry.update(owner_history=previous, brief_hash=state.get("brief_hash"))
            if handoff:
                retry["handoff"] = handoff
            if compatible and not settled:
                # Preserve the open question across a failed call, without a session or cache key.
                retry.update(result=last_result, answered_at=answered_at)
        write_state(path, retry)
        session, reply, usage = invoke(command, folder, session, payload, brief=brief, fallback=fallback)
        answer = json.loads(reply)
        finding = answer.pop("workflow_case", None) if isinstance(answer, dict) else None
        if (not isinstance(answer, dict) or len(answer) != 1 or not set(answer) <= allowed
                or not all(isinstance(v, str) and v.strip() for v in answer.values())):
            raise ValueError("Expected one nonempty advisor result for the requested mode")
        # exec reports cumulative usage on resume, including the earlier turns.
        baseline = state.get("usage", {}) if session == state.get("session") else {}
        turn_usage = {k: v - baseline.get(k, 0) for k, v in usage.items()}
        result = {**answer, "draft_path": str(source), "usage": turn_usage}
        if reporter and finding is not None:
            if (isinstance(finding, dict) and set(finding) == {"topic", "finding"}
                    and all(isinstance(v, str) and v.strip() and "\x00" not in v for v in finding.values())
                    and len(finding["topic"]) <= 120 and len(finding["finding"]) <= FINDING_LIMIT):
                if reporter.local_only is True:
                    # The receiving architect can act on the finding here. Never wake itself.
                    result["local_finding"] = finding
                else:
                    pending.append({**finding, "advisor": "Fable" if advice and not fallback else "Astra",
                                    "run": snapshot["thread"].get("activeRunId") if snapshot else None,
                                    "draft_path": str(source)})
            else:
                print("Discarded malformed optional advisor case", file=sys.stderr)
        state = {
            "pending_findings": pending, "source_thread": origin, "report_topics": topics,
            "session": session if snapshot is not None else None,
            "owner_history": hashes, "recall": recall, "whole_from": history_from, "brief_hash": brief_hash,
            "key": key, "result": result, "usage": usage, "draft_chars": draft_chars,
        }
        if advice:
            state["advisor"] = provider
            state["goal_history"] = reporter.history
            if handoff:
                state["handoff"] = handoff
        write_state(path, state)
        queue_findings(path, state, reporter)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("architect", nargs="?", default="Architect", help="optional attribution for existing callers")
    parser.add_argument("--consult", action="store_true", help="privately review a direction before acting")
    parser.add_argument("--advise", action="store_true", help="require a project architect, never a writer")
    parser.add_argument("--finish", action="store_true", help="assess ending the assignment in this consultation")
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
    now = datetime.now(timezone.utc)
    ahead = [] if args.advise else held_times(draft, now)
    if ahead:
        # Not a helper fault: the architect corrects the draft and runs it again.
        print(f"Astra reply held: the draft reports work finished at, or gives the clock as, "
              f"{', '.join(ahead)}, but it is {now:%H:%M:%S}Z. Say what had actually finished and when "
              f"(from `date -u`), mark anything still running as running, and leave out a clock line "
              f"(the helper gives the advisor the time); then run the helper again. Draft saved at {source}.",
              file=sys.stderr)
        sys.exit(3)
    try:
        try:
            snapshot = conversation(home, thread)
        except (OSError, sqlite3.Error, ValueError, KeyError):
            snapshot = None
        try:
            reporter = CaseReporter.for_parent(home, thread)
        except (ImportError, OSError, ValueError, KeyError, sqlite3.Error):
            reporter = None
        advice = reporter is not None and reporter.advice_only
        if ((args.advise or args.finish) and not advice) or (advice and snapshot is None):
            raise RuntimeError("The private advisor needs a project architect and its owner history.")
        verify_pi_turn(home, thread, snapshot)
        if advice:
            try:
                reporter.observe()
            except (OSError, ValueError, sqlite3.Error) as exc:
                print(f"Goal history unavailable: {exc}", file=sys.stderr)
        notes = owner_notes(home, thread, finish=args.finish) if snapshot is not None else None
        stopped, running = (None, None) if advice else seat_workers(home, thread)
        work = None
        if (args.finish and reporter.local_only and not reporter.needs_writer
                and "QQ_PI_SESSION_FILE" not in os.environ and (home / "workflow-support/programme").is_dir()):
            session = os.getenv("CODEX_THREAD_ID")
            work = sibling("work_programme").execute(home, thread, session, "review")
        result = review(folder, snapshot, args.architect, draft, None if advice else codex_command(home),
                        consult=args.consult, saved_draft=source, reporter=reporter, notes=notes,
                        workers=stopped, running=running, finish=args.finish, work=work)
        if args.finish:
            result = finish_response(result, reporter.goal)
        if advice and reporter.needs_writer and not (args.consult or args.advise):
            # The existing Claude writer handles wording. Only the advisor can file a case.
            private = {k: v for k, v in result.items() if k in RESULT_KINDS or k in ("local_finding", "lead_decision")}
            stopped, running = seat_workers(home, thread)
            result = review(folder / "writer", snapshot, args.architect, draft, codex_command(home),
                            notes=notes, workers=stopped, running=running, wording_only=True)
            result = {**result, "private_advice": private}
            advice = False
        checking = bool(work and "ready" in result)
        late = arrived_since(home, thread, snapshot, checking_finish=checking)
        verify_pi_turn(home, thread, snapshot)
        if checking:
            result = checked_finish(result, reporter, session, work, late)
        if late:
            result = {**result, "owner_wrote_while_this_was_written": late}
        if advice:
            print(json.dumps({k: v for k, v in result.items()
                              if k in RESULT_KINDS or k in ("local_finding", "owner_wrote_while_this_was_written", "lead_decision")}))
            return
        # Never stored with the result: a repeated draft gets the present clock.
        now = datetime.now(timezone.utc)
        result = {**result, "clock": clock_line(unreached_times(draft, now), now)}
        print(json.dumps(result))
    except AdvisorStateDenied:
        raise
    except (OSError, sqlite3.Error, RuntimeError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{error}\nDraft saved at {source}. Retry in this turn. "
                           "Report a persistent failure privately to QQ Workflows.") from error


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as e:
        sys.exit(f"Astra reply unavailable: {e}")
