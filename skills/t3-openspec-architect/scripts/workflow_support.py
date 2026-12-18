"""Deliver registered project decisions and recover the private workflow case inbox."""
import argparse
import hashlib
import importlib.util
from contextlib import closing
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
from urllib.parse import quote, unquote, urlparse


CAP = 8000  # characters a seat's disclosure should stay under; checked on inspection, never at delivery


def registry(home):
    path = home / "workflow-support/registry.json"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    data = json.loads(raw)
    actual = (home / "userdata/environment-id").read_text(encoding="utf-8-sig").strip()
    if data["environmentId"] != actual:
        raise ValueError("workflow registry belongs to another environment")
    return data


def readonly_database(path):
    uri = path.resolve().as_uri() + "?mode=ro"
    return closing(sqlite3.connect(uri, uri=True, timeout=2))


def database(home):
    return readonly_database(home / "userdata/statev2.sqlite")


def native_thread(db, session):
    rows = db.execute("""
        SELECT DISTINCT thread_id FROM orchestration_v2_projection_provider_threads
        WHERE json_extract(payload_json, '$.nativeThreadRef.nativeId') = ?
          AND json_extract(payload_json, '$.nativeThreadRef.strength') = 'strong'
        LIMIT 2""", (session,)).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def resolve_thread(db, thread, session):
    """A hook's T3 thread: its provider session's thread, else the one it was given."""
    if session:
        mapped = native_thread(db, session)
        if mapped and thread and mapped != thread:
            raise ValueError("hook thread and provider session identify different T3 threads")
        thread = mapped or thread
    return thread


def seat(db, thread, seats):
    seen = set()
    while thread and thread not in seen:
        if thread in seats:
            return thread
        seen.add(thread)
        row = db.execute("""
            SELECT json_extract(payload_json, '$.lineage.parentThreadId'),
                   json_extract(payload_json, '$.lineage.relationshipToParent')
            FROM orchestration_v2_projection_threads WHERE thread_id=? AND deleted_at IS NULL
            """, (thread,)).fetchone()
        if not row or row[1] != "subagent":
            return None
        thread = row[0]
    return None


def passage(source, *, body_only=False):
    path = Path(source["path"]).expanduser()
    if not path.is_absolute():
        raise ValueError(f"workflow source must be absolute: {path}")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for field in ("start", "end"):
        if not source.get(field, "").strip():
            raise ValueError(f"empty {field} anchor in {path}")
    starts = [i for i, s in enumerate(lines) if source["start"] in s]
    if len(starts) != 1:
        raise ValueError(f"expected one start anchor {source['start']!r} in {path}")
    first = starts[0]
    # Reflowed prose can wrap the end anchor across lines.
    end, joined, last = " ".join(source["end"].split()), "", None
    for i in range(first, len(lines)):
        piece = " ".join(lines[i].split())
        joined = f"{joined} {piece}" if joined else piece
        if end in joined[-(len(end) + len(piece) + 1):]:
            last = i
            break
    if last is None:
        raise ValueError(f"missing end anchor {source['end']!r} after line {first+1} in {path}")
    body = "\n".join(lines[first:last+1])
    if body_only:
        return body
    text = f"{source['scope']} ({path}, line {first+1})\n" + body
    # A short route must change when its underlying method changes too.
    compact = source.get("compactMethods")
    if compact:
        text += "\nMethods (SHA-256)"
    for name in source.get("methods", []):
        method = Path(name).expanduser()
        if not method.is_absolute():
            raise ValueError(f"method path must be absolute: {method}")
        digest = hashlib.sha256(method.read_bytes()).hexdigest()
        text += f"\n{digest}  {method}" if compact else f"\nMethod: {method} (SHA-256 {digest})"
    return text


def case_records(home, config, db):
    """Join direct and historical T3 reports with the receiver's durable advisor inbox."""
    inbox = config["inbox"]
    if inbox["environmentId"] != config["environmentId"]:
        raise ValueError("case inbox is on the configured receiving environment")
    rows = db.execute("""
        SELECT message_id, json_extract(payload_json,'$.text'), created_at,
               json_extract(payload_json,'$.creationSource')='mcp'
               AND json_extract(payload_json,'$.createdBy')='agent'
               AND json_extract(payload_json,'$.senderThreadId') IS NULL
          FROM orchestration_v2_projection_messages WHERE thread_id=? AND role='user'
           AND (substr(json_extract(payload_json,'$.text'),1,15)='[workflow case]'
                OR message_id IN (SELECT value FROM json_each(?)))
         ORDER BY created_at, message_id""",
        (inbox["threadId"], json.dumps(config.get("existingCases", []))))
    reports = {}
    for key, body, received, from_cli in rows:
        # A transport retry can carry the same incident under a new T3 message
        # ID. Its original case and disposition keep the source's stable ID.
        if from_cli:
            marker = re.match(r"\[workflow case\] (?:Astra advisor|Fable advisor|Advisor helper) "
                              r"(advisor-[0-9a-f]{64})\n", body or "")
            if not marker:
                marker = re.match(r"\[workflow case\] Pi fork (issue-[0-9a-f]{64})\n", body or "")
            if marker:
                key = marker[1]
        reports.setdefault(key, (body, received))
    path = home / "workflow-support/cases.sqlite"
    if path.exists():
        with readonly_database(path) as journal:
            if journal.execute("SELECT 1 FROM sqlite_master WHERE name='advisor_inbox'").fetchone():
                for key, body, received in journal.execute(
                        "SELECT id, report, received FROM advisor_inbox WHERE inbox=? ORDER BY rowid",
                        (inbox["threadId"],)):
                    reports[key] = (body, received)
    return reports


def cases(home, config, db):
    return [(k, v) for k, (v, _) in case_records(home, config, db).items()]


def dispositions(home):
    return sqlite3.connect(home / "workflow-support/cases.sqlite", timeout=5)


def case_history(home, config, db):
    rows = case_records(home, config, db)
    path = home / "workflow-support/cases.sqlite"
    closed = {}
    if path.exists():
        with readonly_database(path) as journal:
            if journal.execute("SELECT 1 FROM sqlite_master WHERE name='dispositions'").fetchone():
                closed = dict(journal.execute("SELECT id, finding FROM dispositions"))
    return [(key, body, closed.get(key), ts) for key, (body, ts) in rows.items()]


def inbox_rows(home, config, db):
    return [(key, body, done) for key, body, done, _ in case_history(home, config, db)]


def queue_summary(home, thread):
    """Give the receiving lead's completion review counts, never private reports."""
    config = registry(home)
    if config["inbox"]["threadId"] != thread:
        raise ValueError("case review belongs to the receiving workflow seat")
    with database(home) as db:
        rows = case_history(home, config, db)
    pending = [stamp for _, _, done, stamp in rows if done is None]
    return dict(received=len(rows), closed=len(rows) - len(pending), open=len(pending),
                oldest_received=min(pending, default=None))


def open_cases(home, config, db):
    """Return the oldest evidence first. A matching topic alone never settles a case."""
    items = []
    for key, body, closed, received in case_history(home, config, db):
        if closed is not None:
            continue
        source = re.search(r"^Reporter: .*? for thread (\S+) in environment (\S+)", body, re.M)
        topic = re.search(r"^Topic: (.+)$", body, re.M)
        items.append(dict(id=key, received=received, thread=source[1] if source else None,
                          environment=source[2] if source else None,
                          topic=topic[1] if topic else body[:120].splitlines()[0]))
    return sorted(items, key=lambda x: str(x["received"]))


def active_parent(db, thread, session, profile):
    row = db.execute("""
        SELECT t.provider_instance_id, p.provider_instance_id, t.project_id,
               json_extract(p.payload_json, '$.nativeThreadRef.nativeId'),
               json_extract(t.payload_json, '$.modelSelection.model')
          FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
            ON p.provider_thread_id=t.active_provider_thread_id AND p.thread_id=t.thread_id
         WHERE t.thread_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
           AND coalesce(json_extract(t.payload_json, '$.lineage.relationshipToParent'), '') != 'subagent'
           AND json_extract(t.payload_json, '$.delegatedFrom') IS NULL
        """, (thread,)).fetchone()
    if not row or row[0] != row[1] or row[2] in profile.get('excludedProjects', []):
        return None
    if session and row[3] and row[3] != session:
        return None
    return row


def direct_main_pin(thread, seat):
    """Pin an explicit direct-main grant. A registered reviewer or URL alone grants nothing."""
    if seat.get('directMain') is True and seat.get('mainOrigin'):
        return hashlib.sha256(json.dumps([thread, seat], sort_keys=True).encode()).hexdigest()


def pi_checkout_pin(root, worktree, thread, guidance):
    """Keep canonical pins byte-for-byte. Bind a linked seat to this Git worktree, not its branch tip."""
    common = root / '.git'
    checkout = root if worktree is None else Path(worktree)
    if (common.resolve(strict=True) != common or not common.is_dir()
            or checkout.resolve(strict=True) != checkout or worktree not in (None, str(checkout))):
        raise ValueError('Wrong checkout')
    def git_dir(directory):
        top, shared, admin = subprocess.check_output(
            ['git', '-C', directory, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir', '--git-dir'],
            env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}, stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, text=True, timeout=6).splitlines()
        if top != str(directory) or shared != str(common):
            raise ValueError('Wrong repository')
        return Path(admin)
    if git_dir(root) != common:
        raise ValueError('Wrong primary')
    if worktree is None:
        return guidance
    admin = git_dir(checkout)
    marker = checkout / '.git'
    if admin.parent != common / 'worktrees' or admin.resolve(strict=True) != admin:
        raise ValueError('Wrong linked checkout')
    # The extension can recheck this witness without spawning Git on every
    # tool or mailbox operation. Moving/replacing either end requires a new plan.
    parts = [guidance, thread, worktree, str(admin)]
    for path in (checkout, admin):
        st = path.stat()
        parts.extend(map(str, (st.st_dev, st.st_ino)))
    for path in (marker, admin / 'gitdir', admin / 'commondir'):
        st = path.lstat()
        if not path.is_file() or path.is_symlink() or st.st_size > 4096:
            raise ValueError('Wrong worktree metadata')
        parts.extend(map(str, (st.st_dev, st.st_ino, st.st_ctime_ns)))
    if (marker.read_text() != f'gitdir: {admin}\n'
            or (admin / 'gitdir').read_text() != f'{marker}\n'
            or (admin / 'commondir').read_text() not in ('../..\n', f'{common}\n')):
        raise ValueError('Expected reciprocal physical Git links')
    return guidance + '.' + hashlib.sha256('\0'.join(parts).encode()).hexdigest()


def pi_project_env(home, settings, name, project):
    """T3 hydrates a machine-disabled instance when a project explicitly enables it."""
    key = 'piProject-' + name
    instance = settings.get('providerInstances', {}).get(key, {})
    switches = {pid: entry['providerInstances'][key] for pid, entry in settings.get('projectSettingsOverrides', {}).items()
                if key in entry.get('providerInstances', {})}
    launcher = home.parent / 'projects/qq-workflows/tools/pi/pi-architect'
    entries = instance.get('environment', [])
    env = {v['name']: v.get('value') for v in entries}
    if (instance.get('driver') != 'pi' or instance.get('enabled') is not False
            or switches != {project: {'enabled': True}}
            or instance.get('config') != {'binaryPath': str(launcher), 'launchArgs': ''}
            or len(entries) != 5 or env.get('QQ_PI_PROJECT_NAME') != name
            or env.get('QQ_PI_PROJECT_ID') != project or env.get('QQ_PI_WORKSPACE') != '1'
            or not re.fullmatch(r'[a-f0-9]{64}(?:\.[a-f0-9]{64})?', env.get('QQ_PI_PROJECT_PIN', ''))
            or env.get('QQ_PI_EFFORT') not in ('high', 'xhigh')):
        return {}
    return env


WORKFLOWS_PROJECT = 'f222c9ae-9138-4e9e-aed8-ac655b6ee144'


def pi_shared_source(home, config, thread, root):
    """The existing seat must itself reference this checkout. No title or cwd inference."""
    path = home / 'workflow-support/registry.json'
    stat = path.stat()
    profile = config['architectProfile']
    rules = config.get('seats', {}).get(thread, [])
    if (path.resolve() != path or stat.st_uid != os.getuid() or stat.st_mode & 0o077 or stat.st_nlink != 1
            or thread == config['inbox']['threadId'] or thread in profile.get('piProjects', {})
            or not any(s.get('draftCheck') in (True, 'advisorOnly') for s in rules)
            or not any(s.get('draftCheck') != 'advisorOnly' for s in rules)
            or not any(Path(p).is_relative_to(root) and Path(p).resolve() == Path(p)
                       for rule in rules for p in [rule['path'], *rule.get('methods', [])])):
        return None
    git = root / '.git'
    if root.resolve() != root or git.resolve() != git or not git.is_dir():
        return None
    metadata = [config['environmentId'], thread, rules, profile['projectAdvisors']['passages']]
    for directory in (root, git):
        st = directory.stat()
        metadata.extend((str(st.st_dev), str(st.st_ino)))
    return hashlib.sha256(json.dumps(metadata, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def pi_shared_file(home, thread):
    # Key on the immutable thread, so moving it cannot create a second binding.
    return home.parent / '.local/share/qq-workflows/pi/projects/bindings' / hashlib.sha256(thread.encode()).hexdigest()


def pi_shared_seat(home, project, thread):
    """A previous launch pins continuity, not permission to launch or change provider."""
    path = pi_shared_file(home, thread)
    try:
        stat = path.stat()
        if (path.resolve() != path or not path.is_file() or stat.st_uid != os.getuid() or stat.st_mode & 0o077
                or stat.st_nlink != 1 or stat.st_size > 1024):
            return None
        seat = json.loads(path.read_text())
        config = registry(home)
        if not re.fullmatch('[a-z][a-z0-9-]{0,47}', seat['name']) or seat['name'] == 'qq-workflows':
            return None
        root = home.parent / 'projects' / seat['name']
        if (seat['projectId'] == project and seat['source'] and
                seat['source'] == pi_shared_source(home, config, thread, root)):
            return seat
    except (OSError, ValueError, TypeError, KeyError):
        return None


def pi_shared_env(home, settings, seat):
    """Route one pinned seat, never install or rewrite a T3 provider or override."""
    if set(seat) != {'name', 'projectId', 'effort', 'sharedPin', 'source'}:
        return {}
    name, project, effort, pin = (seat[k] for k in ('name', 'projectId', 'effort', 'sharedPin'))
    provider = settings.get('providerInstances', {}).get('piWorkflows', {})
    override = settings.get('projectSettingsOverrides', {}).get(project, {}).get('providerInstances', {})
    launcher = home.parent / 'projects/qq-workflows/tools/pi/pi-architect'
    entries = [dict(name=k, value=v, sensitive=False) for k,v in (
        ('QQ_PI_EFFORT', 'xhigh'), ('QQ_PI_WORKSPACE', '1'), ('QQ_PI_PROJECT_ID', WORKFLOWS_PROJECT))]
    legacy = [dict(name='QQ_PI_PRIORITY', value='1', sensitive=False), *entries]
    if (not seat['source'] or not re.fullmatch('[a-z][a-z0-9-]{0,47}', name) or name == 'qq-workflows'
            or not project or project == WORKFLOWS_PROJECT or effort not in ('high','xhigh')
            or not re.fullmatch(r'[a-f0-9]{64}(?:\.[a-f0-9]{64})?', pin)
            or provider.get('driver') != 'pi' or provider.get('enabled') is not True
            or provider.get('config') != dict(binaryPath=str(launcher), launchArgs='')
            or provider.get('environment') not in (entries, legacy)
            or ('piWorkflows' in override and override['piWorkflows'] != {'enabled': True})):
        return {}
    return dict(QQ_PI_PROJECT_NAME=name, QQ_PI_PROJECT_ID=project, QQ_PI_EFFORT=effort,
                QQ_PI_WORKSPACE='1', QQ_PI_PROJECT_PIN=pin)


def pi_shared_effort(db, thread, selection, *, primary, launching=False):
    """Only the shared primary may omit T3's advertised default. Never default a grant."""
    model = dict(instanceId='piWorkflows', model='openai-codex/gpt-6.3-astra')
    def effort(choice):
        if primary and choice == model:
            return 'xhigh'  # pi_shared_env pins discovery to this exact default.
        for value in ('high', 'xhigh'):
            if choice == dict(model, options=[dict(id='thinking', value=value)]):
                return value
    selected = effort(selection)
    if primary and selected:
        # The adapter applies the run selection, not the thread projection.
        # An idle plan or an already bound parent need not have a current run.
        active = db.execute("""SELECT r.payload_json->'$.modelSelection',
                r.provider_instance_id='piWorkflows' AND r.provider_thread_id=t.active_provider_thread_id
            FROM orchestration_v2_projection_runs r JOIN orchestration_v2_projection_threads t ON t.thread_id=r.thread_id
            WHERE r.thread_id=? AND r.status IN ('starting','running') LIMIT 2""", (thread,)).fetchall()
        if (launching and selection == model and not active) or len(active) > 1 or any(
                not current or effort(json.loads(choice or 'null')) != selected for choice, current in active):
            return None
    return selected


def pi_project(home, db, thread, row, profile, settings):
    """An explicit seat, not an arbitrary Pi provider or a similarly named checkout."""
    shared = row[0] == 'piWorkflows'
    seat = pi_shared_seat(home, row[2], thread) if shared else profile.get('piProjects', {}).get(thread)
    if (not seat or seat.get('projectId') != row[2] or row[2] == 'f222c9ae-9138-4e9e-aed8-ac655b6ee144'
            or not registry(home).get('seats', {}).get(thread)):
        return False
    name = seat.get('name', '')
    root = home.parent / 'projects'
    env = pi_shared_env(home, settings, seat) if shared else pi_project_env(home, settings, name, row[2])
    if (not env or not re.fullmatch('[a-z][a-z0-9-]{0,47}', name) or name == 'qq-workflows'
            or row[0] != ('piWorkflows' if shared else 'piProject-' + name) or row[4] != 'openai-codex/gpt-6.3-astra'):
        return False
    def key(value):
        return hashlib.sha256(value.encode()).hexdigest()
    sessions = home.parent / '.local/share/qq-workflows/pi/projects' / key(row[2]) / 'sessions' / key(thread)
    path = Path(row[3])
    if (path.parent != sessions or path.resolve() != path or not path.is_file()
            or (root / name).resolve() != root / name):
        return False
    current = db.execute("""
        SELECT json_extract(t.payload_json,'$.worktreePath'), t.payload_json->'$.modelSelection',
               (SELECT json_extract(value,'$.value') FROM json_each(t.payload_json,'$.modelSelection.options')
                  WHERE json_extract(value,'$.id')='thinking')
        FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
          ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
        JOIN projection_projects q ON q.project_id=t.project_id
        WHERE t.thread_id=? AND t.runtime_mode='full-access' AND q.workspace_root=?
          AND q.deleted_at IS NULL AND q.archived_at IS NULL AND p.owner_node_id IS NULL AND p.driver='pi'
          AND json_extract(p.payload_json,'$.nativeThreadRef.driver')='pi'
          AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
          AND json_extract(t.payload_json,'$.modelSelection.instanceId')=t.provider_instance_id
          AND json_extract(t.payload_json,'$.settledAt') IS NULL
          AND json_extract(t.payload_json,'$.lineage.relationshipToParent') IS NULL
          AND json_extract(t.payload_json,'$.lineage.parentThreadId') IS NULL
          AND json_extract(t.payload_json,'$.forkedFrom') IS NULL
          AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents WHERE child_thread_id=t.thread_id)
    """, (thread, str(root / name))).fetchone()
    if not current:
        return False
    effort = pi_shared_effort(db, thread, json.loads(current[1]), primary=True) if shared else current[2]
    if effort != env['QQ_PI_EFFORT']:
        return False
    pin = env['QQ_PI_PROJECT_PIN']
    if current[0] is None:
        return '.' not in pin
    try:
        with path.open() as stream:
            header = json.loads(stream.readline(16384))
        return (not seat.get('directMain') and not seat.get('mainOrigin')
                and header.get('type') == 'session' and header.get('cwd') == current[0]
                and pin == pi_checkout_pin(root / name, current[0], thread, pin.partition('.')[0]))
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return False


def architect_binding(home, db, thread, session, profile):
    """Bind reminders to the active parent. Codex advice never imports the Claude writer."""
    row = active_parent(db, thread, session, profile)
    if not row:
        return None, []
    settings = json.loads((home / "userdata/settings.json").read_text(encoding="utf-8-sig"))
    instance = settings.get("providerInstances", {}).get(row[0], {})
    projects = profile.get("projectAdvisors")
    if projects and (not row[2] or row[2] == projects["scratchProject"] or not row[3]):
        return None, []
    if (row[0] or '').startswith('piProject-') or (row[0] == 'piWorkflows' and row[2] != WORKFLOWS_PROJECT):
        if projects and pi_project(home, db, thread, row, profile, settings):
            return 'advice', projects['passages']
        return None, []
    if row[0] == "piWorkflows" or instance.get("driver") == "pi":
        # The original Workflows registration is independent of project enrollment.
        project = "f222c9ae-9138-4e9e-aed8-ac655b6ee144"
        env = {v["name"]: v.get("value") for v in instance.get("environment", [])}
        if (not projects or row[0] != "piWorkflows" or instance.get("driver") != "pi"
                or instance.get("enabled") is not True or row[2] != project
                or env.get("QQ_PI_PROJECT_ID") != project or env.get("QQ_PI_WORKSPACE") != "1"
                or row[4] != "openai-codex/gpt-6.3-astra"
                or instance.get("config", {}).get("binaryPath") != str(
                    Path.home() / "projects/qq-workflows/tools/pi/pi-architect")):
            return None, []
        primary = db.execute("""
            SELECT 1 FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
              ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
             WHERE t.thread_id=? AND t.runtime_mode='full-access'
               AND json_extract(t.payload_json, '$.modelSelection.instanceId')=t.provider_instance_id
               AND json_extract(p.payload_json, '$.nativeThreadRef.driver')='pi'
               AND json_extract(p.payload_json, '$.nativeThreadRef.strength')='strong'
        """, (thread,)).fetchone()
        return ("advice", projects["passages"]) if primary else (None, [])
    if instance.get("driver") == "codex":
        if projects:
            return "advice", projects["passages"]
        # Keep older installations working until both the scripts and registry move.
        advice = profile.get("codexAdvisors", {})
        if (row[2] and row[3] and row[4] == "gpt-6.3-astra"
                and advice.get("threads", {}).get(thread) == row[2]):
            return "advice", advice["passages"]
        return None, []
    if instance.get("driver") != "claudeAgent":
        return None, []
    args = shlex.split(instance.get("config", {}).get("launchArgs", ""))
    selected = ""
    for i, arg in enumerate(args):
        if arg == "--append-system-prompt-file" and i + 1 < len(args):
            selected = args[i + 1]
        elif arg.startswith("--append-system-prompt-file="):
            selected = arg.split("=", 1)[1]
    if not selected or Path(selected).resolve() != Path(profile["path"]).resolve():
        return None, []
    return ("advised-writer" if projects else "writer"), profile["passages"]


def goal_observers(home, config):
    """Enumerate candidate leads. The reporter checks the full binding again."""
    profile = config.get("architectProfile", {})
    if not profile.get("projectAdvisors"):
        return list(profile.get("codexAdvisors", {}).get("threads", {}))
    with database(home) as db:
        return [r[0] for r in db.execute("""
            SELECT thread_id FROM orchestration_v2_projection_threads
            WHERE deleted_at IS NULL AND archived_at IS NULL AND active_provider_thread_id IS NOT NULL
              AND coalesce(json_extract(payload_json,'$.lineage.relationshipToParent'),'') != 'subagent'
              AND json_extract(payload_json,'$.delegatedFrom') IS NULL
              AND json_extract(payload_json,'$.settledAt') IS NULL
        """)]


def architect_passages(home, db, thread, session, profile):
    return architect_binding(home, db, thread, session, profile)[1]


def codex_global(db, thread, session):
    """A bound Codex session already loads its own global AGENTS.md."""
    if not db.execute("""
        SELECT 1
          FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
            ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
           AND p.provider_instance_id=t.provider_instance_id
         WHERE t.thread_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
           AND json_extract(p.payload_json,'$.nativeThreadRef.driver')='codex'
           AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
           AND json_extract(p.payload_json,'$.nativeThreadRef.nativeId') IS NOT NULL
           AND (? IS NULL OR json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?)
        """, (thread, session, session)).fetchone():
        return None
    folder = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    path = folder / "AGENTS.md"
    if not (folder / "AGENTS.override.md").is_file() and path.is_file() and path.stat().st_size:
        return path.resolve()


def actor_sources(home, db, config, bound, thread, session, lifecycle, *, strict=False):
    registered = config["seats"].get(bound, [])
    extra = []
    if lifecycle and config.get("architectProfile"):
        profile = config["architectProfile"]
        extra.extend(architect_passages(home, db, thread, session, profile))
        # An ordinary lead also delegates. Keep this independent of writer/advisor eligibility.
        if profile.get("delegation") and active_parent(db, thread, session, profile):
            extra.append(profile["delegation"])
    # This affects delivery only. Advisor bindings and signed project pins
    # continue to use the complete registry, including the source metadata.
    visible = [source for source in registered
               if source.get("draftCheck") != "advisorOnly"
               and (not source.get("seatOnly") or (lifecycle and thread == bound))] + extra
    if lifecycle and visible and (global_file := codex_global(db, thread, session)):
        visible = [s for s in visible if Path(s["path"]).expanduser().resolve() != global_file]
    if strict and lifecycle and thread == bound:
        # Check hidden seat and profile sources without disclosing their text.
        for source in registered + extra:
            if source not in visible:
                passage(source)
    return visible


def worker_pins(home, db, child, session):
    """Restore only current files actually issued to this local delegated assignment."""
    owner = db.execute("""
        SELECT json_extract(t.payload_json,'$.lineage.parentThreadId'),
               json_extract(t.payload_json,'$.forkedFrom.nodeId'),
               json_extract(p.payload_json,'$.nativeThreadRef.nativeId')
          FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
            ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
         WHERE t.thread_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
           AND json_extract(t.payload_json,'$.lineage.relationshipToParent')='subagent'
           AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
        """, (child,)).fetchone()
    if not owner:
        return []
    parent, origin, native = owner
    if not parent or not origin or not native or (session and native != session) or native_thread(db, native) != child:
        return []
    ledger = home / "astra-planner/threads" / hashlib.sha256(parent.encode()).hexdigest() / "outcomes.json"
    try:
        state = json.loads(ledger.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if state["thread"] != parent:
        raise ValueError("commission ledger belongs to another thread")
    paths = state.get("workflows", {}).get("paths", [])
    task = db.execute("""
        SELECT a.subagent_id, json_extract(a.payload_json,'$.prompt')
          FROM orchestration_v2_projection_subagents a
         WHERE a.thread_id=? AND a.child_thread_id=? AND a.origin='app_owned' AND a.status IN ('starting','running','waiting')
           AND a.subagent_id=(SELECT coalesce(json_extract(r.payload_json,'$.delegatedTaskId'),?)
               FROM orchestration_v2_projection_runs r WHERE r.thread_id=? AND r.status<>'queued'
               ORDER BY r.ordinal DESC LIMIT 1)
        """, (parent, child, origin, child)).fetchone()
    if not task:
        return []
    task_id, packet = task
    # Older commissions may predate this ledger's dispatch record. Their actual
    # T3 task prompt and the ledger's current child/task handles still identify them.
    outcomes = [key for key, row in state["rows"].items()
                if row.get("handles", {}).get("childThreadId") == child and row["handles"].get("taskId") == task_id]
    if len(outcomes) != 1:
        return []
    handoffs = []
    for send in state["sends"].values():
        receipt = send.get("receipt") or {}
        if (send.get("outcome") == outcomes[0] and send.get("operation") == "thread-send"
                and receipt.get("threadId") == child and receipt.get("messageId")
                and "Applicable workflow: " in send["payload"]["message"]):
            handoffs.append(receipt["messageId"])
    if handoffs:
        latest = db.execute("""
            SELECT json_extract(m.payload_json,'$.text') FROM orchestration_v2_projection_messages m
              JOIN orchestration_v2_projection_runs r ON r.thread_id=m.thread_id AND r.run_id=m.run_id
             WHERE m.message_id IN (SELECT value FROM json_each(?)) AND m.thread_id=? AND m.role='user'
               AND json_extract(m.payload_json,'$.senderThreadId')=?
               AND coalesce(json_extract(r.payload_json,'$.delegatedTaskId'),?)=?
             ORDER BY m.created_at DESC, m.message_id DESC LIMIT 1
            """, (json.dumps(handoffs), child, parent, origin, task_id)).fetchone()
        if latest:
            packet = latest[0]
    issued = set()
    for line in (packet or "").splitlines():
        match = re.fullmatch(r"Applicable workflow: (?:read (.+) \(SHA-256 [0-9a-f]{64}\) before acting and follow it\."
                             r"|(.+) \(SHA-256 [0-9a-f]{64}\))", line)
        if match:
            issued.add(match[1] or match[2])
    result = []
    for name in paths:
        if name not in issued:
            continue
        path = Path(name)
        if not path.is_absolute():
            raise ValueError(f"workflow source must be absolute: {path}")
        try:
            result.append(f"Applicable workflow: {path} (SHA-256 {hashlib.sha256(path.read_bytes()).hexdigest()})")
        except OSError:
            result.append(f"Workflow source unavailable: {path}. Recover its current location before using it.")
    if issued and not result:
        return ["The previously issued workflow files are no longer bound to this assignment."]
    return result


def steer_receipts(db, parent, child, request=None):
    """Recover stock MCP delivery from T3's own parent, task, message and input intent."""
    if not parent or not child:
        raise ValueError("steers requires the parent thread and --recipient CHILD")
    # Stable request IDs are percent-encoded inside the stock MCP message ID.
    suffix = ":thread-send:" + quote(request, safe="~()*!.'-") if request else None
    rows = db.execute("""
        SELECT m.message_id, m.run_id, json_extract(r.payload_json,'$.delegatedTaskId')
          FROM orchestration_v2_projection_turn_items i
          JOIN orchestration_v2_projection_messages m ON m.message_id=json_extract(i.payload_json,'$.messageId')
               AND m.thread_id=i.thread_id AND m.run_id=i.run_id
          JOIN orchestration_v2_projection_runs r ON r.thread_id=i.thread_id AND r.run_id=i.run_id
          JOIN orchestration_v2_projection_threads t ON t.thread_id=i.thread_id
          JOIN orchestration_v2_projection_subagents a ON a.thread_id=? AND a.child_thread_id=i.thread_id
               AND a.origin='app_owned' AND a.subagent_id=coalesce(json_extract(r.payload_json,'$.delegatedTaskId'),
                                                                   json_extract(t.payload_json,'$.forkedFrom.nodeId'))
         WHERE i.thread_id=? AND i.type='user_message' AND json_extract(i.payload_json,'$.inputIntent')='steer'
           AND m.role='user' AND json_extract(m.payload_json,'$.createdBy')='agent'
           AND json_extract(m.payload_json,'$.creationSource')='mcp' AND json_extract(m.payload_json,'$.senderThreadId')=?
           AND m.message_id GLOB 'message:mcp:*:thread-send:*'
           AND (? IS NULL OR substr(m.message_id,-length(?))=?)
         ORDER BY i.ordinal DESC LIMIT ?""", (parent, child, parent, suffix, suffix, suffix, 2 if request else 20))
    receipts = []
    for message, run, task in rows:
        parts = message.split(":")
        if len(parts) == 5 and parts[2] and parts[4]:
            receipt = dict(messageId=message, threadId=child, runId=run, delivery="steered",
                           clientRequestId=unquote(parts[4]))
            if task:
                receipt["taskId"] = task
            receipts.append(receipt)
    if request and len(receipts) > 1:
        raise ValueError("multiple T3 messages match this request across caller namespaces")
    return receipts


def brief_source(db, parent, child, session, terms):
    """Look up the basis for an attributed art direction, independently of the lead's wording."""
    if not terms or not child or child == parent:
        return ""
    task = db.execute("""
        SELECT a.run_id, a.started_at, json_extract(a.payload_json,'$.prompt'), r.run_id,
               json_extract(p.payload_json,'$.nativeThreadRef.nativeId'), r.ordinal,
               coalesce(json_extract(r.payload_json,'$.delegatedTaskId'),a.subagent_id)=a.subagent_id
          FROM orchestration_v2_projection_threads t
          JOIN orchestration_v2_projection_provider_threads p
            ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
          JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
          JOIN orchestration_v2_projection_subagents a ON a.child_thread_id=t.thread_id
           AND a.thread_id=? AND a.origin='app_owned'
           AND a.subagent_id=json_extract(t.payload_json,'$.forkedFrom.nodeId')
         WHERE t.thread_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
           AND json_extract(t.payload_json,'$.lineage.parentThreadId')=a.thread_id
           AND json_extract(t.payload_json,'$.lineage.relationshipToParent')='subagent'
           AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
           AND r.status<>'queued' ORDER BY r.ordinal DESC LIMIT 1
        """, (parent, child)).fetchone()
    if not task:
        return ""
    run, at, brief, child_run, native, ordinal, same_job = task
    if ordinal != 1 or not same_job or not native or (session and session != native) or native_thread(db, native) != child:
        return ""
    if not re.match(r"Act as the (design|implementation) sub-agent for this task\.\s", brief or ""):
        return ""

    # A subsequent turn can commission a different job. Never carry an earlier source into it.
    messages = db.execute("""
        SELECT created_at, json_extract(payload_json,'$.text') FROM orchestration_v2_projection_messages
         WHERE thread_id=? AND run_id=? AND role='user'
           AND json_extract(payload_json,'$.senderThreadId')=?
           AND json_extract(payload_json,'$.createdBy')='agent'
           AND json_extract(payload_json,'$.creationSource')='mcp'
         ORDER BY created_at, message_id
        """, (child, child_run, parent)).fetchall()
    if not messages or messages[0][1] != brief:
        return ""
    # Shared terms locate evidence only. No claim about agreement or intent follows from a match.
    def topics(text):
        words = set(re.findall(r"[^\W_]+", text.casefold()))
        return {term for term in terms if words.intersection((term, term + "ed", term + "s"))}

    # Routine production notes leave the source of the last attribution intact.
    messages[0] = (at, brief)
    for at, brief in reversed(messages):
        claims = [s for s in re.split(r"(?<=[.!?])\s+", brief or "") if re.search(r"\bowner\b", s, re.I)]
        if claims:
            break
    subjects = topics(" ".join(claims))
    if not subjects:
        return ""
    row = db.execute("""
        SELECT m.message_id, json_extract(m.payload_json,'$.text')
          FROM orchestration_v2_projection_messages m
          JOIN orchestration_v2_projection_turn_items i
            ON i.thread_id=m.thread_id AND i.run_id=m.run_id AND i.turn_item_id='turn-item:message:' || m.message_id
         WHERE m.thread_id=? AND m.run_id=? AND m.created_at<=? AND m.role='user' AND i.type='user_message'
           AND json_extract(m.payload_json,'$.createdBy')='user'
           AND json_extract(m.payload_json,'$.creationSource') IN ('mobile','web')
           AND json_extract(m.payload_json,'$.senderThreadId') IS NULL
           AND json_extract(i.payload_json,'$.senderThreadId') IS NULL
           AND json_extract(m.payload_json,'$.scheduledTaskId') IS NULL
           AND json_extract(i.payload_json,'$.scheduledTaskId') IS NULL
         ORDER BY m.created_at DESC, m.message_id DESC LIMIT 1
        """, (parent, run, at)).fetchone()
    if not row or not isinstance(row[1], str):
        return ""
    excerpts = [s for s in re.split(r"(?<=[.!?])\s+", row[1].strip()) if topics(s) & subjects]
    if not excerpts or sum(map(len, excerpts)) > 640 or all(s in brief for s in excerpts):
        return ""
    return (f"Owner feedback before this brief ({row[0]}, excerpts only).\n"
            "You can rule out the lead’s proposed edit. Keep the original and test the cause on a copy.\n"
            + "\n".join(json.dumps(s, ensure_ascii=False) for s in excerpts))


def render(home, thread=None, session=None, inbox_summary=False, recipient=None, strict=False):
    """The seat's disclosure. Past CAP characters it is still delivered; only an inspection (strict) refuses it."""
    config = registry(home)
    if not config or not (thread or session):
        return ""
    with database(home) as db:
        thread = resolve_thread(db, thread, session)
        bound = seat(db, thread, config["seats"])
        if recipient and (not bound or seat(db, recipient, config["seats"]) != bound):
            return ""
        sources = actor_sources(home, db, config, bound, thread, session,
                                inbox_summary and not recipient, strict=strict)
        parts = []
        for source in sources:
            try:
                parts.append(passage(source))
            except (ValueError, OSError) as exc:
                parts.append(f"Standing decision unavailable for {source['scope']}. Recover the source before relying on this decision. {exc}")
        if (inbox_summary and not recipient) or (recipient and thread == bound):
            evidence = brief_source(db, bound, recipient or thread, None if recipient else session,
                                    config.get("briefSourceTerms", {}).get(bound))
            if evidence:
                parts.append(evidence)
        if inbox_summary and not recipient and thread not in config["seats"]:
            methods = {line.removeprefix("Method: ") for part in parts for line in part.splitlines()
                       if line.startswith("Method: ")}
            for part in parts:
                _, _, compact = part.partition("\nMethods (SHA-256)\n")
                for digest, path in re.findall(r"^([0-9a-f]{64})  (.+)$", compact, re.M):
                    methods.add(f"{path} (SHA-256 {digest})")
            parts.extend(pin for pin in worker_pins(home, db, thread, session)
                         if pin.removeprefix("Applicable workflow: ") not in methods)
        inbox = config["inbox"]
        if inbox_summary and thread == inbox["threadId"] and config["environmentId"] == inbox["environmentId"]:
            pending = open_cases(home, config, db)
            if pending:
                parts.append(f"{len(pending)} open workflow case(s), oldest received {pending[0]['received']}. "
                             "Details via workflow_support.py cases --open or cases --case ID.")
        if strict and sum(map(len, parts)) > CAP:
            raise ValueError(f"workflow disclosure for {bound} is {sum(map(len, parts))} characters, over {CAP}; narrow the registered passages")
        return "\n\n".join(parts)



def hook_context(home, thread, event):
    session = event["session_id"]
    text = render(home, thread, session, inbox_summary=True)
    if not session:
        return text
    cache = home / "workflow-support/delivered.sqlite"
    if not text and not cache.exists():
        return ""
    fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with closing(sqlite3.connect(cache, timeout=2)) as db, db:
        # A receipt lost in a crash only repeats a passage. Waiting for a busy disk to confirm
        # the write can outlast the hook's time limit, and then the session gets nothing.
        db.execute("PRAGMA synchronous=OFF")
        db.execute("CREATE TABLE IF NOT EXISTS delivered(session TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT digest FROM delivered WHERE session=?", (session,)).fetchone()
        if not text:
            if row:
                db.execute("DELETE FROM delivered WHERE session=?", (session,))
                return "There are no current workflow passages for this session. Recheck scope before relying on an earlier passage."
            return ""
        if event["hook_event_name"] == "UserPromptSubmit" and row == (fingerprint,):
            return ""
        db.execute("INSERT OR REPLACE INTO delivered VALUES (?,?)", (session, fingerprint))
    return text


def clock(home, thread, session, now=None):
    """The time of this prompt, for a seat or its worker. A session has no clock and otherwise estimates the hour."""
    config = registry(home)
    if not config or not (thread or session):
        return ""
    with database(home) as db:
        if not seat(db, resolve_thread(db, thread, session), config["seats"]):
            return ""
    return f"Clock at this prompt: {now or datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC."


# A worker instruction sent through T3 carries the time it was written only if
# someone types it. A typed time the clock has not reached misorders the
# worker's record, so the send is refused before it leaves (installed as a
# PreToolUse hook on T3's send tools). Plans and quotations pass.
SEND_TEXT_KEYS = ("task", "message", "text", "prompt")


def stamp_guard(event, now=None):
    texts = [value for key, value in (event.get("tool_input") or {}).items()
             if key in SEND_TEXT_KEYS and isinstance(value, str)]
    if not texts:
        return None
    spec = importlib.util.spec_from_file_location("astra_reply", Path(__file__).with_name("astra_reply.py"))
    astra = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(astra)
    now = now or datetime.now(timezone.utc)
    held = [time for text in texts for time in astra.held_times(text, now, finished_only=False)]
    if not held:
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": (
            f"Not sent: the instruction gives {', '.join(dict.fromkeys(held))}, but it is {now:%H:%M:%S}Z. "
            "Take the time from `date -u` or leave the stamp out (T3 records when it was sent), "
            "write a plan as one (\"by\", \"due\", \"will\"), then send it again.")}}


def delegate_targets(home, thread, session):
    """Return the model and provider pairs for the active parent in this environment."""
    astra = ("gpt-6.3-astra", "codex")
    fable = ("claude-fable-5-2", "claudeAgent")
    default = (astra,)
    if not home or not isinstance(session, str) or not session:
        return default
    try:
        profile = registry(home).get("architectProfile", {})
        grants = profile.get("routedFableDelegates", {})
        if not grants:
            return default
        with database(home) as db:
            bound = native_thread(db, session)
            if not bound or (thread and thread != bound):
                return default
            project = grants.get(bound)
            if not project or project == profile.get("projectAdvisors", {}).get("scratchProject"):
                return default
            row = active_parent(db, bound, session, profile)
            if not row or row[2] != project or row[3] != session or (row[4], row[0]) != fable:
                return default
            if bound in profile.get("routedFableOnly", []):
                return (fable,)
            return astra, fable
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError):
        return default


def delegate_guard(event, home=None, thread=None):
    """Require an explicit allowed target, even when the parent uses that model."""
    if event.get("tool_name") != "mcp__t3-code__delegate_task":
        return None
    target = (event.get("tool_input") or {}).get("target") or {}
    allowed = delegate_targets(home, thread, event.get("session_id"))
    for model, provider in allowed:
        if (target.get("model") == model and target.get("providerInstanceId") == provider
                and target.get("driverKind", provider) == provider):
            return None
    choices = " or ".join(f"target.model {m} and target.providerInstanceId {p}" for m, p in allowed)
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": f"Use {choices} for workers and reviewers. If unavailable, report it and wait."}}


def decision_evidence(cards, question, preceding="", *, budget=1400):
    """Select by situation, before the reader has named an option. Never run a study here."""
    def words(text):
        # An embedded numeric component (e.g. X+3) is not a standalone choice.
        return " " + " ".join(re.findall(r"\w+(?:\+\w+)*", text.casefold())) + " "

    def matches(patterns, text):
        return any(group and all(phrase.strip() and words(phrase) in text for phrase in group)
                   for group in patterns)

    if not cards or not question:
        return ""
    here, prior = words(question), words(preceding)
    selected = [c for c in cards if matches(c["when"], here)]
    if not selected and preceding:
        selected = [c for c in cards if matches(c.get("follow", []), here)
                    and matches(c["when"], prior)]
    if not selected:
        return ""
    parts = []
    for card in selected:
        path = Path(card["path"]).expanduser()
        try:
            if not path.is_absolute() or not path.is_file():
                raise ValueError("missing evidence")
            with path.open("rb") as stream:
                raw = stream.read(8193)
            if len(raw) > 8192 or hashlib.sha256(raw).hexdigest() != card["sha256"]:
                raise ValueError("evidence changed")
            body = raw.decode("utf-8").strip()
        except (OSError, ValueError):
            parts.append(f"Evidence unavailable or changed. Recheck {path} before relying on earlier figures.")
            continue
        item = f"{body}\n{path}"
        parts.append(item if len(selected) == 1 and len(item) <= budget else f"{card['summary']}\n{path}")
    result = "\n\n".join(parts)
    if len(result) <= budget:
        return result
    return ""


def prompt_evidence(home, thread, event, budget):
    prompt = event.get("prompt")
    session = event["session_id"]
    if (event["hook_event_name"] != "UserPromptSubmit" or not session or not isinstance(prompt, str)
            or prompt.lstrip().startswith(("[T3 Code:", "Delegated task ", "[workflow "))):
        return ""
    config = registry(home)
    catalog = config.get("decisionCards")
    if not catalog or (thread and thread not in catalog):
        return ""
    with database(home) as db:
        parent = resolve_thread(db, thread, session)
        cards = catalog.get(parent)
        if not cards or parent not in config["seats"]:
            return ""
        profile = config["architectProfile"]
        if architect_binding(home, db, parent, session, profile)[0] not in ("advice", "advised-writer"):
            return ""
        # A short follow-up can refer to the exchange described in the preceding answer.
        prior = ""
        if len(prompt) <= 160 and any(c.get("follow") for c in cards):
            row = db.execute("""
                SELECT substr(json_extract(payload_json, '$.text'), 1, 2000)
                FROM orchestration_v2_projection_messages
                WHERE thread_id=? AND role='assistant' ORDER BY created_at DESC LIMIT 1
            """, (parent,)).fetchone()
            if row:
                prior = row[0] or ""
    return decision_evidence(cards, prompt, prior, budget=min(budget, 1400))


def programme_context(home, thread, event):
    # Child hooks can carry the parent's native session ID. Do not use a
    # checkout path or the ordinary inherited-worker binding for this view.
    session = event.get("session_id")
    if (not session or event.get("agent_id") or event.get("hook_event_name") not in
            ("UserPromptSubmit", "SessionStart") or not (home/"workflow-support/programme").is_dir()):
        return ""
    try:
        with database(home) as db:
            bound = native_thread(db, session)
        if not bound or (thread and thread != bound) or bound != registry(home)["inbox"]["threadId"]:
            return ""
        spec = importlib.util.spec_from_file_location("work_programme", Path(__file__).with_name("work_programme.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        opening = event["hook_event_name"] == "SessionStart"
        return module.execute(home, bound, session, "context", recover=opening,
                              current=not opening or event.get("source") != "compact")
    except (KeyError, ValueError, TypeError, OSError, sqlite3.Error):
        return ("Programme unavailable. Recheck current sources before relying on earlier status."
                if event.get("hook_event_name") == "SessionStart" else "")


def hook_output(home, thread, event, now=None):
    """The passages when they are due, then the time. The time is last so the text before it stays cacheable."""
    standing = hook_context(home, thread, event)
    stamp = clock(home, thread, event["session_id"], now)
    evidence = prompt_evidence(home, thread, event, CAP - len(standing) - len(stamp) - 4)
    return "\n\n".join(filter(None, [standing, evidence, programme_context(home, thread, event), stamp]))


def hook_evidence(home, config, db, thread, source_path, marker):
    def pending(reason):
        return ValueError(f"{reason} for {thread}. If the reporting lead still needs this result, "
                          "send it directly with the evidence now. Verify the hook separately.")

    row = db.execute("""
        SELECT json_extract(p.payload_json, '$.nativeThreadRef.nativeId')
          FROM orchestration_v2_projection_threads t
          JOIN orchestration_v2_projection_provider_threads p
            ON p.provider_thread_id=t.active_provider_thread_id AND p.thread_id=t.thread_id
         WHERE t.thread_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
           AND json_extract(p.payload_json, '$.nativeThreadRef.strength')='strong'
        """, (thread,)).fetchone()
    if not row or not row[0] or native_thread(db, row[0]) != thread:
        raise pending("no unique active native session")
    session = row[0]
    bound = seat(db, thread, config["seats"])
    text = render(home, thread, session, inbox_summary=True)
    # Check real passages. An inbox count or an unavailable-source notice can also have a receipt.
    matched = False
    sources = actor_sources(home, db, config, bound, thread, session, True)
    for source in sources:
        part = passage(source)
        if part not in text:
            raise ValueError(f"registered passage missing from hook text for {thread}")
        if Path(source["path"]).expanduser() == Path(source_path) and marker in part.partition("\n")[2]:
            matched = True
    if not matched:
        raise ValueError(f"no delivered passage for {thread} contains the specified source and marker")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    path = home / "workflow-support/delivered.sqlite"
    received = None
    if path.exists():
        with readonly_database(path) as cache:
            received = cache.execute("SELECT digest FROM delivered WHERE session=?", (session,)).fetchone()
    if received != (digest,):
        raise pending("no current hook receipt")
    return f"Local hook verified: {thread}, session {session}, SHA-256 {digest}\nSource: {source_path}\nMarker: {marker}"


def operator_evidence(mechanism, actor, method, artifact, rationale, result):
    if mechanism not in ("other-host", "non-hook"):
        raise ValueError("--operator mechanism must be other-host or non-hook")
    parsed = urlparse(artifact)
    if not (parsed.scheme and parsed.netloc):
        path = Path(artifact)
        if not path.is_absolute() or not path.is_file() or not path.stat().st_size:
            raise ValueError("supply a verification artifact URL or a nonempty file at an absolute path")
    return (f"Operator-verified {mechanism}: {actor}\nMethod: {method}\nVerification artifact: {artifact}"
            f"\nRationale: {rationale}\nVerification result: {result}")


def closure_finding(home, config, db, args, finding):
    if not finding or not args.outcome:
        raise ValueError("close requires --outcome and a finding on stdin")
    case_ids = {key for key, _ in cases(home, config, db)}
    if args.case not in case_ids:
        raise ValueError("supply a delivered case ID")
    evidence = [f"Outcome: {args.outcome}", finding]
    if args.outcome == "adopted":
        if args.related_case or not args.trial or not (args.hook or args.operator):
            raise ValueError("adopted requires --trial and evidence from --hook or --operator")
        for fields in [args.trial, *args.hook, *args.operator]:
            if not all(field.strip() for field in fields):
                raise ValueError("evidence fields must be nonempty")
        evidence.append(f"Failure case or artifact: {args.trial[0]}\nTrial result: {args.trial[1]}")
        evidence.extend(hook_evidence(home, config, db, *fields) for fields in args.hook)
        evidence.extend(operator_evidence(*fields) for fields in args.operator)
    else:
        if args.trial or args.hook or args.operator:
            raise ValueError("trial and delivery evidence flags belong to an adopted outcome")
        if args.outcome in ("duplicate", "supplementary"):
            if args.related_case == args.case or args.related_case not in case_ids:
                raise ValueError("supply a different delivered --related-case")
            evidence.append(f"Related case: {args.related_case}")
        elif args.related_case:
            raise ValueError("--related-case belongs to a duplicate or supplementary outcome")
    return "\n".join(evidence)


def close_case(home, config, db, args, finding):
    with closing(dispositions(home)) as journal, journal:
        # The receiving seat's delivered text includes the count before this closure.
        # Serialize closures so another close cannot change that count during verification.
        journal.execute("BEGIN IMMEDIATE")
        record = closure_finding(home, config, db, args, finding)
        journal.execute("CREATE TABLE IF NOT EXISTS dispositions(id TEXT PRIMARY KEY, finding TEXT NOT NULL)")
        journal.execute("INSERT INTO dispositions(id, finding) VALUES (?,?)", (args.case, record))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("operation", choices=["hook", "context", "route", "cases", "close", "steers"])
    p.add_argument("--thread", default=os.getenv("T3CODE_THREAD_ID"))
    p.add_argument("--request", help="look up one stock steer by its clientRequestId")
    p.add_argument("--case")
    p.add_argument("--open", action="store_true", help="list open case topics and sources, oldest first")
    p.add_argument("--outcome", choices=["adopted", "supplementary", "duplicate", "non-method"])
    p.add_argument("--related-case")
    p.add_argument("--trial", nargs=2, metavar=("ARTIFACT", "RESULT"))
    p.add_argument("--hook", nargs=3, action="append", default=[], metavar=("THREAD", "SOURCE", "MARKER"))
    p.add_argument("--operator", nargs=6, action="append", default=[],
                   metavar=("MECHANISM", "ACTOR", "METHOD", "ARTIFACT", "RATIONALE", "RESULT"))
    p.add_argument("--recipient", help="only disclose to a worker of the same seat")
    p.add_argument("--lifecycle", action="store_true", help="inspect session hook context without recording delivery")
    args = p.parse_args()
    if args.open and (args.operation != "cases" or args.case):
        p.error("--open is for cases without --case")
    if args.lifecycle and (args.operation != "context" or args.recipient):
        p.error("--lifecycle is for inspecting context for the session itself")
    home = Path(os.getenv("T3CODE_HOME") or Path.home() / ".t3")
    if args.operation == "hook":
        event = json.load(sys.stdin.buffer)
        if event.get("hook_event_name") == "PreToolUse":
            decision = delegate_guard(event, home, args.thread) or stamp_guard(event)
            if decision:
                print(json.dumps(decision))
            return
        # Native clients share provider processes. Never infer the seat from cwd.
        context = hook_output(home, args.thread, event)
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event["hook_event_name"],
                                                    "additionalContext": context}}))
    elif args.operation == "steers":
        with database(home) as db:
            print(json.dumps(steer_receipts(db, args.thread, args.recipient, args.request)))
    elif args.operation == "context":
        text = render(home, args.thread, recipient=args.recipient, inbox_summary=args.lifecycle)
        print(text)
        if args.lifecycle:
            render(home, args.thread, inbox_summary=True, strict=True)
    else:
        config = registry(home)
        if not config:
            raise ValueError(f"workflow registry missing or empty: {home / 'workflow-support/registry.json'}")
        inbox = config["inbox"]
        if args.operation == "route":
            print(json.dumps(inbox))
            return
        if args.thread != inbox["threadId"]:
            raise ValueError("case review belongs to the receiving workflow seat")
        with database(home) as db:
            if args.operation == "cases":
                if args.open:
                    print(json.dumps(open_cases(home, config, db)))
                    return
                rows = inbox_rows(home, config, db)
                if args.case:
                    rows = [row for row in rows if row[0] == args.case]
                    if not rows:
                        raise ValueError("unknown case ID")
                print(json.dumps([dict(id=k, report=v, disposition=d) for k, v, d in rows]))
            else:
                finding = sys.stdin.buffer.read().decode("utf-8-sig").strip()
                close_case(home, config, db, args, finding)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        sys.exit(f"Workflow support: {exc}")
