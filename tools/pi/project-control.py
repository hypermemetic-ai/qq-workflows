"""Guarded project lead only. No caller-selected command, ref, checkout or remote."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[2] / 'skills/t3-openspec-architect/scripts'
sys.path.insert(0, str(SCRIPTS))
import astra_reply as advisor
import workflow_support as support

HOME = Path.home() / '.t3'
THREAD = os.environ.get('T3CODE_THREAD_ID')
MAIN = 'refs/heads/main'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def live():
    env = os.environ
    profile = support.registry(HOME)['architectProfile']
    shared = env.get('QQ_PI_SHARED_SEAT')
    seat = (support.pi_shared_seat(HOME, env['QQ_PI_PROJECT_ID'], THREAD) if shared
            else profile.get('piProjects', {}).get(THREAD))
    require(seat and (not shared or (shared == THREAD and not env.get('QQ_PI_MAIN'))), 'Wrong project lead')
    root = Path.home() / 'projects' / seat['name']
    source = env['QQ_PI_SESSION_FILE']
    require(not env.get('QQ_PI_REQUEST') and env.get('QQ_PI_REVIEW') == '1'
            and env.get('T3_PI_RUNTIME_MODE') == 'full-access'
            and env.get('QQ_PI_WORKSPACE') == '1' and env.get('QQ_PI_PROJECT_ID') == seat['projectId']
            and env.get('QQ_PI_PROJECT_NAME') == seat['name']
            and Path(env.get('T3CODE_HOME') or HOME) == HOME and (root / '.git').is_dir()
            and (root / '.git').resolve() == root / '.git', 'Wrong project lead')
    with support.database(HOME) as db:
        db.execute('BEGIN')
        current = db.execute('''SELECT json_extract(payload_json,'$.worktreePath')
            FROM orchestration_v2_projection_threads WHERE thread_id=?''', (THREAD,)).fetchone()
        require(current and str(Path.cwd()) == (str(root) if current[0] is None else current[0])
                and (current[0] is None or not env.get('QQ_PI_MAIN')), 'Wrong project lead')
        if current[0] is not None or shared:
            settings = json.loads((HOME/'userdata/settings.json').read_text(encoding='utf-8-sig'))
            binding = support.pi_shared_env(HOME, settings, seat) if shared else support.pi_project_env(
                HOME, settings, seat['name'], seat['projectId'])
            require(binding and binding['QQ_PI_PROJECT_PIN'] == env.get('QQ_PI_PROJECT_PIN'), 'Wrong project lead')
        role, passages = support.architect_binding(HOME, db, THREAD, source, profile)
        require(role == 'advice' and passages, 'No registered project lead')
        runs = db.execute('''SELECT r.run_id, a.attempt_id FROM orchestration_v2_projection_runs r
            JOIN orchestration_v2_projection_threads t ON t.thread_id=r.thread_id
            JOIN orchestration_v2_projection_run_attempts a ON a.run_id=r.run_id AND a.thread_id=t.thread_id
            WHERE t.thread_id=? AND t.provider_instance_id=? AND r.status='running' AND a.status='running'
              AND r.provider_thread_id=t.active_provider_thread_id AND a.provider_thread_id=r.provider_thread_id
              AND r.provider_instance_id=t.provider_instance_id AND a.provider_instance_id=t.provider_instance_id
              AND a.attempt_id=json_extract(r.payload_json,'$.activeAttemptId')
              AND json_extract(a.payload_json,'$.nativeThreadId')=?
              AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_runs q WHERE q.thread_id=t.thread_id
                              AND (q.status='queued' OR q.ordinal>r.ordinal))''',
                          (THREAD, 'piWorkflows' if shared else 'piProject-' + seat['name'], source)).fetchall()
    require(len(runs) == 1, 'Project run stopped or replaced')
    return seat, list(runs[0])


def consult(data, current):
    # The lead sends the draft and relevant verbatim evidence, not a Git diff.
    reporter = advisor.CaseReporter.for_parent(HOME, THREAD)
    require(reporter and reporter.advice_only and reporter.direct_advice and reporter.draft_checks,
            'Required draft checks unavailable')
    require(data['draft'].strip(), 'Missing draft')
    args = [sys.executable, '-IB', SCRIPTS/'astra_reply.py', '--advise']
    if data.get('finish'):
        args.append('--finish')
    result = json.loads(subprocess.check_output(args, input=data['draft'].encode(), timeout=440))
    require(live() == current, 'Project review superseded')
    print(json.dumps(result))


GIT_ENV = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
GIT_ENV.update(GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0')


def git(*args, index=None, body=b''):
    env = dict(GIT_ENV, GIT_INDEX_FILE=str(index)) if index else GIT_ENV
    return subprocess.check_output(['git', *args], input=body, env=env, timeout=40)


def checked_tree(base, tree, pin, paths):
    # Compare Git's raw object IDs, modes and paths to the signed worker result.
    # Neither the advisor nor the tool response needs the patch.
    raw = git('diff-tree','-r','--no-renames','--no-abbrev','-z',base,tree,'--')
    require(raw and sha256(raw).hexdigest() == pin['index'], 'Accepted staged work changed')
    fields = raw[:-1].split(b'\0')
    names = sorted(p.decode() for p in fields[1::2])
    require(0 < len(paths) <= 64 and all(0 < len(path) <= 512 for path in paths)
            and names == sorted(paths), 'Name exactly the accepted paths')
    objects = set()
    for row in fields[::2]:
        old, new, before, after, _ = row[1:].split()
        require({old,new} <= {b'000000', b'100644', b'100755'}, 'Expected ordinary text files')
        objects.update(oid for oid in (before, after) if oid.strip(b'0'))
    # Bound the inputs to Git's binary check, not the size of a chat message.
    sizes = git('cat-file','--batch-check=%(objectsize)', body=b'\n'.join(objects)+b'\n')
    require(sum(map(int, sizes.splitlines())) <= 16 * 1024 * 1024, 'Changed blobs exceed 16 MiB')
    stats = git('diff','--no-ext-diff','--no-textconv','--numstat','--no-renames',base,tree,'--')
    require(not re.search(b'(?m)^-\t-\t', stats), 'Expected ordinary text files')


def remote():
    oid, ref = git('ls-remote','--exit-code','origin',MAIN).decode().split()
    require(ref == MAIN, 'Project destination changed')
    return oid


def publish(data, current):
    seat, run = current
    topic = data.get('staged', {}).get('topic')
    if topic:
        repository = 'hypermemetic-ai/' + seat['name']
        require(os.environ.get('QQ_PI_SHARED_SEAT') == THREAD and not os.environ.get('QQ_PI_MAIN')
                and repository == topic['repository'] == os.environ.get('QQ_PI_PR')
                and seat['sharedPin'] == data['staged']['authorization']
                and re.fullmatch(r'refs/heads/(main|t3/[a-zA-Z0-9][a-zA-Z0-9._-]*)', topic['from'])
                and re.fullmatch('[0-9a-f-]{36}', data['request']), 'Project destination changed')
        origin = 'https://github.com/' + repository + '.git'
        branch = 't3/pi-' + data['request'] if topic['from'] == MAIN else topic['from'].removeprefix('refs/heads/')
        target = 'refs/heads/' + branch
    else:
        require(not os.environ.get('QQ_PI_SHARED_SEAT') and Path.cwd() == Path.home() / 'projects' / seat['name'],
                'Direct main delivery not authorized')
        origin = seat.get('mainOrigin')
    pin = data['staged']
    base = pin['base']
    source = Path(os.environ['QQ_PI_SESSION_FILE'])
    request = source.parents[2]/'requests'/data['request']

    def check(head, tree, *, initial=False):
        require(live() == current and (request/f"result-{data['revision']}").is_file()
                and not (request/'revoked').exists()
                and not (request/f"steer-{data['revision']+1}").exists(), 'Project run stopped or replaced')
        if topic:
            # T3 resolves GitHub separately from Git. One ordinary origin,
            # no alternate gh selection, push routing or config rewrites.
            admin = Path(git('rev-parse','--absolute-git-dir').decode().strip())
            require(not any((admin/p).exists() for p in ('MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD',
                    'BISECT_START','sequencer','rebase-apply','rebase-merge')), 'Project base changed')
            names = git('config','--name-only','--list').decode().lower().splitlines()
            require(not os.environ.get('GH_REPO') and not os.environ.get('GH_HOST')
                    and git('remote') == b'origin\n' and not any(
                        n.startswith(('url.', 'remote.pushdefault', 'push.followtags')) or n.endswith('.pushremote')
                        or n.startswith('remote.origin.') and n not in ('remote.origin.url', 'remote.origin.fetch')
                        for n in names)
                    and git('config','--get-all','remote.origin.fetch') == b'+refs/heads/*:refs/remotes/origin/*\n'
                    and git('rev-parse','refs/remotes/origin/main').strip().decode() == base,
                    'Project destination changed')
            require(sha256(git('ls-files','-z','--others','--exclude-standard')).hexdigest() == topic['untracked'],
                    'Accepted staged work changed')
        else:
            grant = support.direct_main_pin(THREAD, seat)
            require(grant and grant == os.environ.get('QQ_PI_MAIN') == pin['authorization'],
                    'Direct main delivery not authorized')
        ref = (topic['from'] if initial else target) if topic else MAIN
        require(git('rev-parse','--path-format=absolute','--git-common-dir','--show-toplevel').decode().splitlines()
                == [str(Path.home()/'projects'/seat['name']/'.git'), str(Path.cwd())]
                and '\n' not in origin and git('remote','get-url','--all','origin').decode() == origin+'\n'
                and git('remote','get-url','--push','--all','origin').decode() == origin+'\n'
                and git('symbolic-ref','HEAD').strip() == ref.encode()
                and (ref != MAIN or git('rev-parse','--symbolic-full-name','@{u}').strip() == b'refs/remotes/origin/main'),
                'Project destination changed')
        require(git('rev-parse','HEAD').decode().strip() == head, 'Project base changed')
        require(git('write-tree').decode().strip() == tree and not git('diff','--name-only','-z'),
                'Accepted staged work changed')

    def tips():
        refs = dict(line.split()[::-1] for line in git('-c','http.followRedirects=false','ls-remote','--refs',
                                                        'origin',MAIN,target).decode().splitlines())
        require(refs.get(MAIN) == base, 'Remote main moved')
        return refs.get(target)

    if data['action'] == 'commit':
        require(not (request/'commit').exists(), 'Local commit needs reconciliation' if topic else
                'Commit already recorded. Use push with that commit')
        subject = data['subject']
        require(subject.strip() == subject and 0 < len(subject) <= 240 and not re.search(r'[\r\n\x00]', subject),
                'Supply a one-line change description')
        tree = git('write-tree').decode().strip()
        check(base, tree, initial=True)
        checked_tree(base, tree, pin, data['paths'])
        if topic:
            require(not tips(), 'Topic already published')
            check(base, tree, initial=True)
            if topic['from'] == MAIN:
                git('switch','-q','--no-track','--no-overwrite-ignore','-c',branch,base)
        else:
            require(git('rev-parse','@{u}').decode().strip() == base == remote(), 'Remote main moved')
        # Keep hooks. A separate index prevents concurrent staging from entering the commit.
        with tempfile.TemporaryDirectory(dir=os.environ['QQ_JOB_TMP']) as folder:
            index = Path(folder)/'index'
            git('read-tree',tree,index=index)
            check(base, tree)
            git('commit','-q','--cleanup=verbatim','-m',subject,index=index)
        head = git('rev-parse','HEAD').decode().strip()
        check(head, tree)
        require(git('show','-s','--format=format:%P%n%T%n%B',head) == f'{base}\n{tree}\n{subject}\n'.encode(),
                'Local commit needs reconciliation')
        result = dict(head=head, tree=tree, run=run)
        if topic:
            result.update(branch=branch, repository=repository)
        print(json.dumps(result))
        return

    # Only the saved, signed outcome of this execution's commit. Never recommit
    # or infer success from local tracking refs, even after an ambiguous push.
    saved = data['saved']
    head, tree = saved['head'], saved['tree']
    if topic:
        require(saved['branch'] == branch and saved['repository'] == repository and
                data['action'] in ('prepare','verify'), 'Project destination changed')
        check(head, tree)
        tip = tips()
        if data['action'] == 'prepare':
            # Publish the exact signed object, never whatever HEAD points to
            # when the host runs. An up-to-date upstream suppresses T3's push.
            require(tip in (None, head), 'Topic already published')
            check(head, tree)
            if tip is None:
                git('-c','http.followRedirects=false','push','--porcelain','--no-follow-tags',
                    '--recurse-submodules=no','origin',head+':'+target)
            require(tips() == head, 'Check remote before retrying')
            check(head, tree)
            git('branch','--set-upstream-to=origin/'+branch,branch)
        else:
            require(tip == head, 'Project destination changed')
        check(head, tree)
        require(git('rev-parse','--symbolic-full-name','@{u}').strip().decode() == 'refs/remotes/origin/'+branch
                and git('rev-parse','@{u}').strip().decode() == head, 'Project destination changed')
        print(json.dumps(dict(branch=branch,head=head)))
        return
    require(data['action'] == 'push' and run == saved['run'], 'Project run stopped or replaced')
    check(head, tree)
    tip = remote()
    check(head, tree)
    if tip == head:
        print(head, 'already on origin/main')
        return
    require(tip == base == git('rev-parse','@{u}').decode().strip(), 'Remote main moved')
    try:
        git('push','--porcelain','--no-follow-tags','--recurse-submodules=no','origin',head+':'+MAIN)
        check(head, tree)
        require(remote() == head, 'Check remote before retrying')
    except subprocess.SubprocessError as exc:
        raise ValueError('Push unconfirmed. Reconcile before pushing this same commit again') from exc
    print(head, 'verified on origin/main')


if __name__ == '__main__':
    data = json.load(sys.stdin)
    if data.get('action') in ('commit','push','prepare','verify'):
        publish(data, live())
    else:
        consult(data, live())
