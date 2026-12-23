"""Verify Pi registrations and read the private workflow case journal."""
import argparse
import hashlib
from contextlib import closing
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
from urllib.parse import urlparse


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


def passage(source):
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
    """Join direct and historical T3 reports with the receiver's durable case journal."""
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


def project_excluded(profile, project):
    # The scratch project used to be recorded only inside the retired route.
    return (not project or project in profile.get("excludedProjects", [])
            or project == profile.get("scratchProject")
            or project == profile.get("projectAdvisors", {}).get("scratchProject"))


def project_sources(sources):
    # Some old registries contain private passages never issued to any lead.
    return [s for s in sources if s.get("draftCheck") != "advisorOnly"]


def pi_shared_source(home, config, thread, root):
    """The existing seat must itself reference this checkout. No title or cwd inference."""
    path = home / 'workflow-support/registry.json'
    stat = path.stat()
    profile = config['architectProfile']
    rules = project_sources(config.get('seats', {}).get(thread, []))
    if (path.resolve() != path or stat.st_uid != os.getuid() or stat.st_mode & 0o077 or stat.st_nlink != 1
            or thread == config['inbox']['threadId'] or thread in profile.get('piProjects', {})
            or not any(Path(p).is_relative_to(root) and Path(p).resolve() == Path(p)
                       for rule in rules for p in [rule['path'], *rule.get('methods', [])])):
        return None
    git = root / '.git'
    if root.resolve() != root or git.resolve() != git or not git.is_dir():
        return None
    metadata = [config['environmentId'], thread, rules]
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
        if (not project_excluded(config['architectProfile'], project)
                and seat['projectId'] == project and seat['source'] and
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
            or not project_sources(registry(home).get('seats', {}).get(thread, []))):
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


def registered_project(home, db, thread, session, profile):
    row = active_parent(db, thread, session, profile)
    if not row or project_excluded(profile, row[2]) or not row[3]:
        return False
    if (row[0] or '').startswith('piProject-') or (row[0] == 'piWorkflows' and row[2] != WORKFLOWS_PROJECT):
        settings = json.loads((home / "userdata/settings.json").read_text(encoding="utf-8-sig"))
        return pi_project(home, db, thread, row, profile, settings)
    return False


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
        if args.related_case or not args.trial or not args.operator:
            raise ValueError("adopted requires --trial and evidence from --operator")
        for fields in [args.trial, *args.operator]:
            if not all(field.strip() for field in fields):
                raise ValueError("evidence fields must be nonempty")
        evidence.append(f"Failure case or artifact: {args.trial[0]}\nTrial result: {args.trial[1]}")
        evidence.extend(operator_evidence(*fields) for fields in args.operator)
    else:
        if args.trial or args.operator:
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
        # Serialize verification and recording of the disposition.
        journal.execute("BEGIN IMMEDIATE")
        record = closure_finding(home, config, db, args, finding)
        journal.execute("CREATE TABLE IF NOT EXISTS dispositions(id TEXT PRIMARY KEY, finding TEXT NOT NULL)")
        journal.execute("INSERT INTO dispositions(id, finding) VALUES (?,?)", (args.case, record))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("operation", choices=["route", "cases", "close"])
    p.add_argument("--thread", default=os.getenv("T3CODE_THREAD_ID"))
    p.add_argument("--case")
    p.add_argument("--open", action="store_true", help="list open case topics and sources, oldest first")
    p.add_argument("--outcome", choices=["adopted", "supplementary", "duplicate", "non-method"])
    p.add_argument("--related-case")
    p.add_argument("--trial", nargs=2, metavar=("ARTIFACT", "RESULT"))
    p.add_argument("--operator", nargs=6, action="append", default=[],
                   metavar=("MECHANISM", "ACTOR", "METHOD", "ARTIFACT", "RATIONALE", "RESULT"))
    args = p.parse_args()
    if args.open and (args.operation != "cases" or args.case):
        p.error("--open is for cases without --case")
    home = Path(os.getenv("T3CODE_HOME") or Path.home() / ".t3")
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
