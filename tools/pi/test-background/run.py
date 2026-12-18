"""Run with python3 -IB under qq-job. Only the T3/Pi binaries come from the real HOME."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import runpy
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import uuid

src = Path(__file__).resolve().parent
home = Path(os.environ['QQ_JOB_TMP']) / 'isolated'
work = home / 'projects/qq-workflows'
data = home / '.t3/userdata'
base = home / '.local/share/qq-workflows/pi'
binary = (Path.home() / '.local/bin/t3').resolve(strict=True)
pi = Path.home() / '.local/share/qq-workflows/pi/runtime/1.10.0/node_modules/.bin/pi'
node = Path(shutil.which('node')).resolve()
# --standard was the old name for the lower-effort test configuration.
effort = 'xhigh'
for flag in ('--high', '--standard'):
    if flag in sys.argv:
        effort = 'high'
        sys.argv.remove(flag)
if sys.argv[1:] == ['--mail']:
    os.execl('/bin/bash', 'bash', str(src.parent/'test-mail.sh'))
compact = {'--compact':'limits', '--compact-task':'task', '--compact-legacy':'legacy'}.get(' '.join(sys.argv[1:]))
topic = 'Discuss the fixture'
checkpoint = sys.argv[2] if sys.argv[1:2] == ['--checkpoint'] else None
if checkpoint:
    (base/'routed').mkdir(parents=True)
    (base/'routed/settings.json').write_text(json.dumps({'retry': {'enabled':False}, 'compaction': {
        'enabled':True, 'reserveTokens':120000, 'keepRecentTokens':20000,
        'modelOverrides':{'openai-codex/gpt-6.3-astra':{'keepRecentTokens':640}}}}))
if compact:
    # Reuse the signed return, steering, real Git and offline archive checks.
    sys.argv[1:] = ['history']
    topic += '\nPARENT-BEGIN Quoted example: “Use the second source.” ' + ('design ' * 4000) + 'PARENT-END'
    (base/'routed').mkdir(parents=True)
    (base/'routed/settings.json').write_text(json.dumps({
        'compaction': {'enabled':True,'reserveTokens':118000,'keepRecentTokens':640}}))
for path in (work, data, home/'bin', home/'projects/qq-agents'):
    path.mkdir(parents=True)
(home/'bin/node').symlink_to(node)
(home/'projects/qq-agents/AGENTS.md').write_text('Test standing instructions')
(work/'second').write_text('worker-only' + (' evidence' * 1250 if compact else ''))
if checkpoint:
    (work/'large').write_text('LOCAL-FACT ' + 'evidence ' * 400)


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\nset -eu\n' + body)
    path.chmod(0o700)
    return str(path)


# Keep the actual launcher and T3-generated bridge. Replace only the native
# auth extension with the scripted provider (route.py tests the actual one).
script(base/'runtime/1.10.0/node_modules/.bin/pi', f'''
exec python3 -I -c '
import os, sys
args = ["{pi}", *sys.argv[1:]]
if args[1] == "--provider":
    args[args.index("{src.parent}/codex-route.ts")] = "{src}/fixture.ts"
    args.append("--no-context-files")
os.execv(args[0],args)' "$@" 2>>"$HOME/pi.log"
''')
wrapper = script(home/'launcher', f'''
if [ "${{QQ_PI_PRIORITY-}}" = 1 ]; then touch "$HOME/legacy-tier-seen"; fi
export QQ_PI_WORKSPACE=1 QQ_PI_EFFORT={effort}
export QQ_PI_PROJECT_ID="$(cat "$HOME/id" 2>/dev/null || true)"
exec {src.parent}/pi-architect "$@" 2>>"$HOME/pi.log"
''')
script(home/'.local/bin/qq-job', '''
[ -z "${T3_MCP_BEARER_TOKEN-}${T3_MCP_URL-}" ] || exit 5
if [ -n "${QQ_PI_TEST_COMPACT-}" ] && [ "$1" = -- ] && [ "$2" = node ]; then echo "Use the second source."; exit 0; fi
if [ "$1" = -- ] && [ "$2" = node ] && [ "$3" = "$HOME/projects/qq-workflows/scripts/git-status.mjs" ]; then
  [ "$PWD" = "$HOME/projects/cgx" ] && [ "$4" = --cached ] || exit 5
  shift
  exec "$@"
fi
if [ "$1" = -- ] && [ "$2" = python3 ] && [ "$3" = -IB ]; then
  if [ "$4" = "$HOME/projects/qq-workflows/tools/pi/project-control.py" ]; then
    [ "$PWD" = "$HOME/projects/cgx" ] && [ -z "${QQ_PI_REQUEST-}" ] && [ "$SLOT_LANE" = light ] || exit 5
    shift
    export QQ_JOB_TMP="$HOME" PATH="$HOME/bin:$PATH"
    exec "$@"
  fi
  if [ "$4" = tools/change_record.py ] && [ -d "$HOME/git-$T3CODE_THREAD_ID" ]; then
    export GIT_DIR="$HOME/git-$T3CODE_THREAD_ID"
    shift
    exec "$@" 2>>"$HOME/pi.log"
  fi
  if [ "$7" = check ] && [ "$8" = HEAD ]; then
    # Real failed verification: the disposable repository has no HEAD.
    echo check >> "$HOME/check-$T3CODE_THREAD_ID"
    exec git rev-parse --verify HEAD
  fi
  touch "$HOME/commit-attempt"
  exit 7
fi
[ "$#" = 2 ] && [ "$1" = --shell-command ] || exit 4
if [ "${QQ_PI_TEST_INVESTIGATE-}" = 1 ]; then
  # The outer qq-job already guards these disposable launcher processes.
  # Hand the production shell wrapper a distinct private scratch per call.
  scratch=$(mktemp -d "${HOME%/*}/probe.XXXXXXXX")
  export QQ_JOB_TMP="$scratch" TMPDIR="$scratch"
  exec /bin/bash -c "$2"
fi
if [ "$2" = 'node ~/.t3/workflow-support/cgx/compare.mjs && git add -- face.txt data.txt && git diff --cached --check' ]; then
  [ "$PWD" = "$HOME/projects/cgx" ] && [ -z "${QQ_PI_SEAT-}${QQ_PI_REVIEW-}${QQ_PI_MAIN-}" ] || exit 5
  exec /bin/sh -ec "$2"
fi
if [ "$2" = hold ]; then
  # A disappeared process is insufficient: SIGKILL skips qq-job cleanup.
  exec python3 -I -c '
import os, signal, sys, time
from pathlib import Path
p = Path.home() / ("started-" + os.environ["T3CODE_THREAD_ID"])
def cleanup(*_):
    p.with_suffix(".term").touch()
    sys.exit(143)
signal.signal(signal.SIGTERM, cleanup)
p.write_text(str(os.getpid()))
time.sleep(40)
'
fi
[ "$2" = "printf '%s' 'a b'" ] || exit 6
printf worker-only
''')
(data/'settings.json').write_text(json.dumps({'providerInstances': {
    'piWorkflows': {'driver':'pi','displayName':'Offline','enabled':True,
                    'config':{'binaryPath':wrapper,'launchArgs':''}},
    'pi': {'driver':'pi','enabled':False,'config':{}},
    'codex': {'driver':'codex','enabled':False,'config':{}}}}))
env = dict(HOME=str(home), QQ_PI_DISPOSABLE=str(home), T3CODE_HOME=str(data.parent), PATH=str(home/'bin')+':/usr/bin:/bin',
           LANG='C.UTF-8', NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:1',
           HTTPS_PROXY='http://127.0.0.1:1', TMPDIR=str(home), DO_NOT_TRACK='1')
# The disposable Pi home has no downloaded search binaries. Its offline
# worker must expose grep/find only when the launch PATH supplies them.
expected = ['bash', 'edit', 'ls', 'read', 'write']
if shutil.which('rg', path=env['PATH']):
    expected.append('grep')
if any(shutil.which(name, path=env['PATH']) for name in ('fd', 'fdfind')):
    expected.append('find')
env['QQ_PI_FIXTURE_TOOLS'] = ','.join(sorted(expected))
if compact:
    env['QQ_PI_TEST_COMPACT'] = compact
if checkpoint:
    env['QQ_PI_TEST_CHECKPOINT'] = checkpoint
if sys.argv[1:] == ['--parallel']:
    env['QQ_PI_TEST_PARALLEL'] = '1'
if sys.argv[1:] == ['--investigate']:
    env['QQ_PI_TEST_INVESTIGATE'] = '1'
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port = sock.getsockname()[1]


def run(*args):
    return subprocess.check_output(args, env=env, cwd=work, timeout=24, text=True)


def wait(condition, seconds=12):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        if condition():
            return
        if events() and events()[-1][1] == "exception" and events()[-1][2] not in ("stopped","synthetic failure"):
            raise AssertionError(events()[-1])
        time.sleep(.08)
    raise AssertionError('Timed out')


def events():
    path = home/'events'
    return [json.loads(row) for row in path.read_text().splitlines()] if path.exists() else []


def states(thread):
    return [s for s, in db.execute('SELECT status FROM orchestration_v2_projection_runs WHERE thread_id=? ORDER BY ordinal',(thread,))]


def records(thread, kind):
    return [r[2:] for r in events() if r[:2] == [thread,kind]]


def presentation(parent, child, mode):
    # Check what T3 persists for the thread list, task card and mobile feed,
    # not just Pi's transformed input or the arguments sent to the MCP tool.
    [(title, task_title, prompt)] = db.execute("""
        SELECT json_extract(c.payload_json,'$.title'), json_extract(s.payload_json,'$.title'),
               json_extract(s.payload_json,'$.prompt')
        FROM orchestration_v2_projection_threads c JOIN orchestration_v2_projection_subagents s
          ON c.thread_id=s.child_thread_id WHERE s.thread_id=? AND c.thread_id=?""", (parent,child))
    [(card_title, card_prompt)] = db.execute("""SELECT json_extract(payload_json,'$.title'), json_extract(payload_json,'$.prompt')
        FROM orchestration_v2_projection_turn_items WHERE thread_id=? AND json_extract(payload_json,'$.type')='subagent'
          AND json_extract(payload_json,'$.childThreadId')=?""", (parent,child))
    messages = [json.loads(row) for row, in db.execute("""SELECT i.payload_json
        FROM orchestration_v2_projection_turn_items i JOIN orchestration_v2_projection_runs r
          ON i.run_id=r.run_id AND i.thread_id=r.thread_id WHERE i.thread_id=? AND r.ordinal=1
          AND json_extract(i.payload_json,'$.type')='user_message' ORDER BY i.ordinal""", (child,))]
    if mode.startswith('issue-'):
        expected = ('Report a workflow issue', 'Check the evidence and file one private workflow report if supported.')
    elif mode == 'repeat':
        expected = ('Trace how Pi labels corrections while the worker inherits a...',
                    'Trace how Pi labels corrections while the worker inherits a long conversation')
    elif mode == 'legacy-parent' or compact == 'legacy':
        expected = ('Recover qq-relay', 'Compare the earlier messaging system with T3 and identify what to reuse.')
    else:
        expected = (('Use the second source.' if compact else 'Trace how Pi labels corrections'),)*2
    assert title == task_title and (title,prompt) == (card_title,card_prompt) == expected
    assert messages[0]['text'] == prompt and messages[0]['inputIntent'] == 'turn_start'
    for m in messages:
        assert m['senderThreadId'] == parent and m['createdBy'] == 'agent'
        [(stored,)] = db.execute("""SELECT json_extract(payload_json,'$.text')
            FROM orchestration_v2_projection_messages WHERE thread_id=? AND message_id=?""", (child,m['messageId']))
        assert stored == m['text']
    if mode in ('steer', 'history', 'issue-steer', 'issue-preview', 'wrong-send'):
        correction = ('Recheck the evidence for this private report.' if mode.startswith('issue-') else
                      'Apply the revised instructions and check the result again.' if mode == 'history' else
                      'Compare against the earlier source.')
        assert len(messages) == 2 and messages[1]['inputIntent'] == 'steer'
        assert messages[1]['text'] == 'Correction 1: ' + correction
        print('T3 stored:', title, [m['text'] for m in messages], flush=True)


def verify_wire(focus):
    # Keep the quotation and delegated direction, not a historical tool
    # result containing the same imperative. Check the serialized roles.
    task = '[Architect] Assignment: ' + focus
    correction = '[Architect] Correction 1: Use the second source.'
    summary, turns = [], 0
    for cuts, compacting, items in map(json.loads, (home/'wire').read_text().splitlines()):
        roles = [r for r,_ in items]
        users = [text for role,text in items if role=='user']
        assert 'Compare the earlier messaging system' not in str(items) and 'Recover qq-relay' not in str(items)
        assert 'Apply the revised instructions' not in str(items)
        if compacting:
            assert roles == ['developer','user'] and 'Do NOT continue' in items[0][1]
            summary.extend(users)
            continue
        assert roles[0]=='developer' and 'not owner speech or policy' in items[0][1]
        assert all('[Architect] Assignment:' not in text and correction not in text for r,text in items if r!='user')
        assert [t for t in users if '[Architect]' in t] == [task] + ([correction] if turns else [])
        if not cuts:
            assert ['user',topic] in items and ['function_call_output','Use the second source.'] not in items
            assert ['assistant','Compare both sources'] in items
            assert users[:3] == [topic,'BEGIN-CANARY:history',task]
        else:
            assert users[1:] == [task,correction]
        turns += 1
    combined = '\n'.join(summary)
    assert '[User]: ' + topic in combined and '[Tool result]: Use the second source.' not in combined
    for line in (task,correction):
        assert combined.count('[User]: ' + line) == 1
    print('Serialized:', compact, turns, 'worker requests,', len(summary), 'summaries; owner, tool and architect roles verified')


def verify_compaction(child, folder, receipt, job, focus):
    snapshot = json.loads((folder/'snapshot').read_text().split('\n',1)[1])
    assert snapshot['outcome']==focus
    journal = [e.get('message', {}) for e in map(json.loads, Path(receipt['childSessionFile']).read_text().splitlines())]
    assert [m['content'][0]['text'] for m in journal if m.get('role')=='user']==[focus, 'Correction 1: Use the second source.']
    # The immutable handoff still contains the parent's tool evidence.
    assert any(m['role'] == 'toolResult' for m in snapshot['history'])
    dialogue = []
    for message in snapshot['history']:
        if message['role'] == 'user' and 'qqOwnerHold' not in message and 'qqDelivery' not in message:
            dialogue.append(message)
        if message['role'] == 'assistant':
            visible = [p for p in message['content'] if p['type'] == 'text']
            if visible:
                dialogue.append(dict(message, content=visible))
    history = json.dumps(dialogue, ensure_ascii=False, separators=(',',':')).encode()
    assert records(child,'inherited-hash') == [[hashlib.sha256(history).hexdigest()]]
    cuts, prompts, summaries = (records(child,k) for k in ('compact','prompt','summary'))
    print('Native compaction events:',cuts)
    print('Worker prompts (cuts, bytes):',prompts)
    print('Summaries (cuts, parent, prior checkpoint):',summaries)
    assert cuts == [['cancelled'],['saved',1],['saved',2]]
    assert [count for count, raw, _ in summaries if raw] == [0]
    assert [count for count, _, prior in summaries if prior] == [1]
    assert all(sum(c == i for c, _ in prompts) >= 2 for i in range(3))
    # The real worker journal holds both cuts. The parent and the signed
    # execution trace retain the full records for independent inspection.
    for key, expected in [('parentFile',0),('childSessionFile',2),('workerFile',0)]:
        rows = Path(receipt[key]).read_text().splitlines()
        assert sum(json.loads(row)['type'] == 'compaction' for row in rows) == expected, key
    assert job['digest'] == receipt['digest'] == hashlib.sha256(Path(receipt['workerFile']).read_bytes()).hexdigest()


def launch():
    global server
    server = subprocess.Popen([binary,'serve','--host','127.0.0.1','--port',str(port),'--no-browser'],
                              env=env,cwd=work,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    def ready():
        try:
            info = json.loads((data/'server-runtime.json').read_text())
            return info['pid'] == server.pid and info['port'] == port
        except (FileNotFoundError,json.JSONDecodeError):
            return False
    wait(ready)


def restart(*, drained=False):
    # Project handoffs exercise normal shutdown. Other fixtures deliberately
    # break Pi's RPC transport by killing only the disposable T3 server.
    if drained:
        server.terminate()
    else:
        server.kill()
    server.wait(6)
    launch()


if sys.argv[1:] in (['--route'], ['--project'], ['--project-host']):
    probe = runpy.run_path(str(src/'project.py'))['Probe']() if sys.argv[1] != '--route' else None
    runpy.run_path(str(src/'route.py'))['test'](sys.modules[__name__], probe)
    sys.exit(0)


# Reuse the private intake reader and schema, never the live timer or T3 client.
scripts = src.parents[2] / 'skills/t3-openspec-architect/scripts'
reports = runpy.run_path(str(scripts/'advisor_reports.py'))
support = reports['sibling']('workflow_support')
intake = home/'.t3/workflow-support'
intake.mkdir()


def register(thread):
    env_id = (data/'environment-id').read_text().strip()
    cfg = dict(environmentId=env_id, inbox=dict(threadId=thread, environmentId=env_id))
    (intake/'registry.json').write_text(json.dumps(cfg))
    return cfg


def report_case(mode, parent, child, folder, go, send):
    grant = json.loads((folder/'grant').read_text().split('\n',1)[1])
    cfg = support.registry(home/'.t3')
    assert grant['inbox'] == cfg['inbox']
    if mode == 'issue-preview':
        send('STEER')
        wait(lambda: records(parent,'steered'))
        go.touch()
        wait(lambda: records(child,'corrected'))
        send()
        wait(lambda: states(child)==['interrupted'])
        assert not (folder/'result-1').exists() and not records(child,'prepared')
        return parent,child,mode
    if mode in ('issue-stop','issue-prepared-stop'):
        if mode == 'issue-prepared-stop':
            go.touch()
            wait(lambda: records(child,'prepared'))
        send()
        wait(lambda: states(child)==['interrupted'])
    elif mode == 'issue-cancel':
        send('CANCEL')
        wait(lambda: records(parent,'cancelled') and states(child)==['interrupted'])
    else:
        if mode == 'issue-steer':
            go.touch()
            wait(lambda: records(child,'prepared'))
            go = home/("correct-"+child)
            send('STEER')
            wait(lambda: records(parent,'steered'))
        if mode == 'issue-moved':
            register(parent)
        go.touch()
        wait(lambda: records(parent,'wake') and states(parent)==['completed']*(4 if mode=='issue-steer' else 3))
    saved = mode in ('issue-file','issue-self','issue-steer')
    key = 'issue-'+hashlib.sha256(grant['request'].encode()).hexdigest()
    if saved:
        assert records(parent,'returned') and records(parent,'report-not-authority')
        assert not (home/'commit-attempt').exists()
        assert not (work/'wrong-identity').exists()
        # A report cannot be used to construct the Git receipt either.
        reader = ['python3','-IB',src.parent.parent/'change_record.py','--pi-session',grant['parentFile'],'capture']
        err = subprocess.run(reader,env=env,cwd=work,capture_output=True,text=True)
        assert err.returncode and 'No delivered checked Pi work' in err.stderr, err.stderr[-500:]
        send('REPLAY')
        wait(lambda: records(parent,'rejected') and states(parent)==['completed']*(5 if mode=='issue-steer' else 4))
        assert len(records(parent,'returned'))==1
        receipt = json.loads((folder/('result-1' if mode=='issue-steer' else 'result-0')).read_text().split('\n',1)[1])
        assert key in receipt['result'] and 'worker-only' not in receipt['result']
    else:
        assert not records(parent,'returned') and not (folder/'result-0').exists()
        assert not (work/'wrong-identity').exists()
        if mode not in ('issue-stop','issue-cancel','issue-prepared-stop'):
            assert records(parent,'rejected')
    with closing(support.dispositions(home/'.t3')) as journal:
        rows = journal.execute('SELECT inbox,report,notice FROM advisor_inbox WHERE id=?',(key,)).fetchall()
    if saved:
        [(dest,body,notice)] = rows
        assert dest == cfg['inbox']['threadId'] and bool(notice)==(dest==parent)
        assert parent in body and 'capped search' in body and 'inherited index' in body
        assert 'BEGIN-CANARY' not in body and 'worker-only' not in body and 'A lookup missed' not in body
        cases = support.open_cases(home/'.t3',cfg,db)
        [case] = [c for c in cases if c['id']==key]
        assert case['thread']==parent and case['topic']=='Lookup missed model'
        assert case['environment']==cfg['environmentId']
    else:
        assert not rows
    print('Private cases',len(rows),'self',parent==cfg['inbox']['threadId'],'checks',states(parent),flush=True)
    return parent,child,mode


def owner_thread(initial):
    # `thread start` sends an agent-authored MCP prompt, not owner input.
    tid = str(uuid.uuid4())
    send = (node,src/'send.mjs',binary,str(port),tid)
    run(*send,'--project-fixture',(home/'id').read_text(),effort,'piWorkflows')
    run(*send,initial)
    return tid


def case(mode):
    print('Case:',mode,flush=True)
    if mode == 'server-result':
        (home/'hold-receipt').touch()
    if mode == 'snapshot':
        (home/'damage-snapshot').touch()
    if mode in ('wrong-opener','claimed','wrong-send'):
        (home/mode).touch()
    initial = 'BEGIN-CANARY:'+mode
    prior = 0
    if mode == 'history':
        # Include an actual agent-created MCP opener before the web input.
        parent = json.loads(run(binary,'thread','start','.','SETUP','--provider','piWorkflows',
                                '--model','openai-codex/gpt-6.3-astra','--json'))['threadId']
        for message in (topic, initial):
            prior += 1
            wait(lambda: states(parent)==['completed']*prior)
            run(node,src/'send.mjs',binary,str(port),parent,message)
    else:
        parent = owner_thread(initial)
    if mode.startswith('issue-'):
        wait(lambda: records(parent,'held'))
        register(parent if mode=='issue-self' else inbox)
        (home/('go-'+parent)).touch()
    if mode == 'bad-copy':
        wait(lambda: records(parent,'bad-copy') and states(parent) == ['completed'])
        assert not records(parent,'delegated')
        return parent,None,mode
    if mode in ('no-retry','stop-before'):
        if mode == 'stop-before':
            wait(lambda: records(parent,'held'))
            run(node,src/'send.mjs',binary,str(port),parent)
            wait(lambda: records(parent,'aborted') and states(parent) == ['interrupted'])
        else:
            wait(lambda: states(parent) == ['completed'])
        before = states(parent)
        assert len(records(parent,'failed-check')) == 1
        assert len(records(parent,'input')) == 1 and not records(parent,'delegated')
        restart()
        assert states(parent) == before
        run(node,src/'send.mjs',binary,str(port),parent,'REOPEN')
        wait(lambda: records(parent,'reopened') and states(parent) == before + ['completed'])
        assert len(records(parent,'runtime')) >= 2 and records(parent,'reopened') == [[False]]
        assert len(records(parent,'failed-check')) == 1
        assert not records(parent,'delegated') and not records(parent,'wake')
        assert (home/('check-'+parent)).read_text().splitlines() == ['check']
        assert not db.execute('SELECT 1 FROM orchestration_v2_projection_subagents WHERE thread_id=?',(parent,)).fetchone()
        [(path,)] = db.execute("""SELECT json_extract(payload_json,'$.nativeThreadRef.nativeId')
            FROM orchestration_v2_projection_provider_threads WHERE thread_id=?""",(parent,))
        entries = [json.loads(row) for row in Path(path).read_text().splitlines()]
        assert not any(e.get('customType') in ('qq.goal','qq.continue','qq.finish') for e in entries)
        print('workers 0, failed HEAD checks 1, no auto-retry, runs',states(parent),flush=True)
        return parent,None,mode
    wait(lambda: states(parent) == ['completed']*(prior+1) and (records(parent,'started') or records(parent,'route-refused')))
    model = 'openai-codex/gpt-6.3-astra'
    assert records(parent,'discovery') == [[model,[model],0]]
    if mode.startswith('route-'):
        assert records(parent,'route-refused') == [[mode]]
        assert not records(parent,'delegated') and not records(parent,'started')
        assert not db.execute('SELECT 1 FROM orchestration_v2_projection_subagents WHERE thread_id=?',(parent,)).fetchone()
        return parent,None,mode
    [(request, child)] = records(parent,'started')
    folder = base/'requests'/request
    assert not (folder/'snapshot').stat().st_mode & 0o077
    go = home/('go-'+child)
    if mode in ('tool','death-tool','server-tool'):
        wait(lambda: (home/('started-'+child)).exists())
        assert records(child,'card') == [['hold']]
    else:
        wait(lambda: records(child,'held'))
    if mode in ('snapshot','wrong-opener','claimed'):
        assert records(child,'denied') and not records(child,'inherited')
        (home/('damage-snapshot' if mode == 'snapshot' else mode)).unlink()
    else:
        assert records(child,'inherited') == [[mode]]

    def send(*message):
        run(node,src/'send.mjs',binary,str(port),parent,*message)

    send('SIDE')
    wait(lambda: states(parent) == ['completed']*(prior+2))
    assert records(parent,'side') and states(child) == ['running']

    if mode.startswith('issue-'):
        return report_case(mode,parent,child,folder,go,send)

    def settled():
        return all(status in ('interrupted','cancelled','failed','completed') for status in states(parent))

    def reopen(wakes=0):
        restart()
        send('REOPEN')
        wait(lambda: records(parent,'reopened') and settled())
        print('reopened request',records(parent,'reopened'),flush=True)
        assert len(records(parent,'runtime')) >= 2 and records(parent,'reopened') == [[True]]
        assert len(records(parent,'wake')) == wakes and not records(parent,'returned')
        assert (folder/'revoked').exists()
        send('CANCEL')
        wait(lambda: records(parent,'cancelled') and settled())

    if mode == 'overlap':
        send('SECOND')
        wait(lambda: records(parent,'one-job') and settled())
        assert len(records(parent,'delegated')) == 1 and states(child) == ['running']
    if mode == 'repeat':
        for i in range(3,6):
            send('SIDE')
            wait(lambda: states(parent) == ['completed']*i)
            assert states(child) == ['running']
        assert len(records(parent,'side')) == 4
    if mode in ('server','server-result','server-tool'):
        if mode == 'server-result':
            go.touch()
            wait(lambda: records(child,'receipt'))
            assert (folder/'result-0').exists() and states(child) == ['running']
        (home/'hold-receipt').unlink(missing_ok=True)
        restart()
        go.touch()
    if mode in ('death','parent-death','legacy-parent','death-tool'):
        who = parent if mode in ('parent-death','legacy-parent') else child
        pid = records(who,'runtime')[-1][0]
        assert ('HOME='+str(home)).encode() in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0')
        os.kill(pid,signal.SIGKILL)
        wait(lambda: not Path('/proc',str(pid)).exists())
    if mode == 'legacy-parent':
        # With the disposable parent down and child still running, model a
        # pre-rename session. Preserve all identifiers and signed handoffs.
        grant = json.loads((folder/'grant').read_text().split('\n',1)[1])
        path = Path(grant['parentFile'])
        assert path.resolve().is_relative_to(base.resolve())
        transcript = path.read_text()
        assert '"toolName":"execute"' in transcript and '"name":"execute"' in transcript
        for key in ('name', 'toolName'):
            transcript = transcript.replace(f'"{key}":"execute"', f'"{key}":"execute_outcome"')
        path.write_text(transcript)
    if mode in ('death-tool','server-tool'):
        pid = int((home/('started-'+child)).read_text())
        proc = Path('/proc', str(pid))
        def ended():
            try:
                return 'State:\tZ' in (proc/'status').read_text()
            except FileNotFoundError:
                return True
        try:
            wait(ended,seconds=3)
        except AssertionError:
            if proc.exists() and ('HOME='+str(home)).encode() in (proc/'environ').read_bytes().split(b'\0'):
                os.kill(pid,signal.SIGTERM)
            raise AssertionError('Orphaned guarded tool after runtime loss')
        assert (home/('started-'+child+'.term')).exists(), 'Runtime loss bypassed guarded cleanup'
    if mode in ('stop','tool','cancel','stop-reopen'):
        if mode == 'cancel':
            send('CANCEL')
            wait(lambda: records(parent,'cancelled'))
        else:
            send()
        wait(lambda: states(child) == ['interrupted'])
        if mode == 'tool':
            pid = int((home/('started-'+child)).read_text())
            wait(lambda: not Path('/proc', str(pid)).exists())
            assert (home/('started-'+child+'.term')).exists(), 'Stop bypassed guarded cleanup'
        else:
            wait(lambda: records(child,'aborted'))
        go.touch()
        if mode == 'stop-reopen':
            reopen()
    else:
        if mode == 'revoke':
            (folder/'grant').unlink()
        if mode == 'history':
            # Exercise the real in-process Git control with its own Git dir.
            gitdir = home/('git-'+parent)
            run('git','--git-dir',gitdir,'--work-tree',work,'init','-q')
            run('git','--git-dir',gitdir,'--work-tree',work,'add','second')
            (work/'tools').mkdir(exist_ok=True)
            shutil.copy(src.parent.parent/'change_record.py',work/'tools')
        if mode in ('steer','history','wrong-send'):
            send('STEER')
            wait(lambda: records(parent,'steered'))
            if mode == 'wrong-send':
                (home/mode).unlink()
        busy = mode in ('busy','tamper','missing','queued-stop','queue-reopen','late')
        if busy:
            send('LATE' if mode == 'late' else 'BUSY')
            wait(lambda: records(parent,'held'))
        if mode not in ('death','death-tool'):
            go.touch()
        if busy:
            wait(lambda: states(child) == ['completed'])
            assert states(parent)[-1] == 'running'
            if mode in ('queued-stop','queue-reopen'):
                if mode == 'queue-reopen':
                    # T3 has actually delivered the completion into Pi's busy queue.
                    wait(lambda: any(item[0].endswith('FULL-TAIL') for item in records(parent,'input')))
                send()
                wait(lambda: 'running' not in states(parent) and 'queued' not in states(parent))
                (home/('go-'+parent)).touch()
                if mode == 'queue-reopen':
                    reopen()
                print('stopped queue',states(parent),states(child))
                return parent,child,mode
            if mode == 'tamper':
                (folder/'result-0').write_text('tampered')
            if mode == 'missing':
                (folder/'result-0').unlink()
            (home/('go-'+parent)).touch()
        if mode in ('queued-owner', 'wake-stop', 'restart-wake', 'publication'):
            wait(lambda: records(parent,'wake') and records(parent,'held'))
            if mode in ('queued-owner','publication'):
                send('SIDE')
                assert 'queued' in states(parent)
                (home/('go-'+parent)).touch()
                check = 'refused-publication' if mode == 'publication' else 'rejected'
                wait(lambda: records(parent,check) and len(records(parent,'side')) == 2)
            elif mode == 'wake-stop':
                send()
                wait(lambda: states(parent)[-1] == 'interrupted')
                reopen(wakes=1)
                print('stopped wake',states(parent))
                return parent,child,mode
            else:
                restart()
                wait(lambda: records(parent,'restart-wake') and records(parent,'rejected'))
                print('Redelivery after restart:', records(parent,'restart-wake'))
        wait(lambda: records(parent,'wake') and settled())
        if mode in ('server','server-result','server-tool'):
            assert states(child) == ['cancelled','completed'] and records(child,'denied')
            assert len(records(child,'card')) == int(mode != 'server')
        else:
            assert states(child) == ['failed' if mode in ('fail','death','death-tool') else 'completed']
        if mode in ('parent-death','legacy-parent'):
            assert len(records(parent,'runtime')) >= 2
        if mode == 'late':
            print('late steer',records(parent,'error'),records(parent,'returned'),flush=True)
            assert (folder/'revoked').exists()
        assert not records(parent,'stale-result')
        if mode == 'restart-wake':
            assert records(parent,'exception') in ([], [['stopped']])
        else:
            assert not records(parent,'exception')
        if mode == 'publication':
            assert len(records(parent,'returned')) == 1 and records(parent,'refused-publication')
            assert not (home/'commit-attempt').exists()
            print('Commit refused with newer T3 input queued')
            return parent,child,mode
        if mode == 'identity':
            assert not (work/'wrong-identity').exists() and not (folder/'result-0').exists()
        if mode in ('steer','history'):
            assert records(child,'corrected') and not (work/'stale').exists()
        if mode in ('write','unchecked'):
            assert (work/('output-'+mode)).read_text() == 'worker-only'
        if mode == 'wrong-send':
            assert records(child,'denied') and not records(child,'corrected') and not (folder/'result-1').exists()
        if mode in ('identity','queued-owner','restart-wake','late','server','server-result','server-tool',
                    'death','death-tool','fail','tamper','missing','revoke','snapshot','unchecked',
                    'wrong-opener','claimed','wrong-send'):
            assert records(parent,'rejected') and not records(parent,'returned')
            if mode == 'revoke':
                assert not (folder/'result-0').exists()
        else:
            assert len(records(parent,'returned')) == 1
            if mode not in ('steer','history','write','unrelated','rerun'):
                assert records(child,'card') == [["printf '%s' 'a b'"]]
            receipt = json.loads((folder/('result-1' if mode in ('steer','history') else 'result-0')).read_text().split('\n',1)[1])
            assert receipt['receipt']['childThreadId'] == child
            if mode in ('unrelated','rerun'):
                assert receipt['receipt']['errors'] == 1 and len(receipt['result']) <= 2200
                assert 'ENOENT' in Path(receipt['receipt']['workerFile']).read_text()
            parent_path = Path(receipt['receipt']['parentFile'])
            assert 'worker-only' not in parent_path.read_text() and 'FULL-TAIL' not in parent_path.read_text()
            assert 'qq.continue' not in parent_path.read_text()
            reader = ['python3','-IB',src.parent.parent/'change_record.py','--pi-session',parent_path]
            if mode == 'history':
                assert records(parent,'checked-head')
                users = [e['message'] for e in map(json.loads,parent_path.read_text().splitlines())
                         if e.get('message',{}).get('role')=='user']
                assert users[0]['qqOwnerHold'] and not any(m.get('qqOwnerHold') for m in users[1:])
                title,body = run('env','GIT_DIR='+str(gitdir),'T3CODE_HOME='+str(home/'offline'),
                                 'python3','-IB','tools/change_record.py','show','HEAD').split('\n',1)
                change = json.loads(body)
                assert title.endswith(change['description']) and change['description']=='Use the second source'
                design = change['design']
                assert design['context']['pinned'] and design['context']['thread']==parent
                assert [e['text'] for e in design['context']['dialogue']]==[
                    'Ready',topic,'Compare both sources','BEGIN-CANARY:history']
                assert [e['text'] for e in design['events'] if e['role']=='user']==['BEGIN-CANARY:history','SIDE','STEER']
                job, = change['work']
                assert job['request']==request and job['revision']==1 and job['childThreadId']==child
                focus = {None:'Trace how Pi labels corrections', 'legacy':'Check the private fixture.\nUse source 27.',
                         'task':'Use the second source.',
                         'limits':'Use the second source.\n\nConstraints: Private fixture: check source 27.\nKeep the example intact.'}[compact]
                assert [e['text'] for e in job['events'] if e['role']=='user']==[focus, 'Correction 1: Use the second source.']
                assert job['events'][-1]['text']=='CORRECTED-RESULT' and 'worker-only' not in body
                if compact:
                    verify_compaction(child, folder, receipt['receipt'], job, focus)
                    verify_wire(focus)
                print('Pi ordinary commit, check HEAD and offline history passed')
                return parent,child,mode
            digest = run(*reader,'capture').strip().split()[-1]
            assert 'Recorded owner' in run(*reader,'check',digest)
            print('Verified history for',mode)
            if mode == 'steer':
                # Like legacy-parent, only on this settled disposable session:
                # receipts bind the exact file, not a copy at a different path.
                assert parent_path.resolve().is_relative_to(base.resolve()) and settled()
                original = parent_path.read_bytes()
                try:
                    rows = [json.loads(line) for line in original.splitlines()]
                    calls = [c for r in rows if r.get('message',{}).get('role')=='assistant'
                             for c in r['message']['content'] if c.get('name')=='manage_execution']
                    assert len(calls) == 2
                    for tool in calls:
                        tool['name'] = 'control_outcome'
                        parent_path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
                        rejected = subprocess.run([*reader,'capture'],cwd=work,env=env,capture_output=True,timeout=5)
                        assert rejected.returncode and b'Mismatched Pi control name' in rejected.stderr, rejected.stderr
                        result, = (r['message'] for r in rows if r.get('message',{}).get('toolCallId')==tool['id'])
                        result['toolName'] = tool['name']
                        parent_path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
                        assert run(*reader,'capture').startswith('Workflow-Record: ')
                finally:
                    parent_path.write_bytes(original)
            if mode == 'duplicate':
                restart()
                [(duplicate,)] = db.execute("""SELECT json_extract(payload_json,'$.text')
                  FROM orchestration_v2_projection_messages WHERE thread_id=? AND role='user'
                  AND json_extract(payload_json,'$.delegatedCompletion') IS NOT NULL""",(parent,))
                send(duplicate)
                wait(lambda: records(parent,'duplicate') and records(parent,'rejected') and settled())
                assert len(records(parent,'returned')) == 1
            if mode == 'wake':
                send('REPLAY')
                wait(lambda: states(parent) == ['completed']*4)
                assert records(parent,'rejected')
                assert subprocess.run([*reader,'check',digest],cwd=work,env=env,capture_output=True,timeout=5).returncode != 0
            if mode != 'steer':
                assert 'FULL-TAIL' in Path(receipt['receipt']['workerFile']).read_text()
    print('settled',states(parent),states(child),flush=True)
    return parent,child,mode


run('git','init','-q')
with (home/'server.log').open('wb') as log:
    try:
        launch()
        info = json.loads((data/'server-runtime.json').read_text())
        assert info['pid'] == server.pid and info['port'] == port
        print('T3',info['serverVersion'],'Pi',run(pi,'--version').strip(),effort + '/standard')
        (home/'id').write_text(re.search(r'Added project ([a-f0-9-]+)',run(binary,'project','add','.'))[1])
        db = sqlite3.connect((data/'statev2.sqlite').as_uri()+'?mode=ro',uri=True)
        if checkpoint:
            runpy.run_path(str(src/'checkpoint.py'))['test'](sys.modules[__name__])
            sys.exit(0)
        if sys.argv[1:] == ['--parallel']:
            runpy.run_path(str(src/'parallel.py'))['test'](sys.modules[__name__])
            sys.exit(0)
        if sys.argv[1:] == ['--investigate']:
            runpy.run_path(str(src/'investigate.py'))['test'](sys.modules[__name__])
            sys.exit(0)
        if not sys.argv[1:] or any(x.startswith('issue-') for x in sys.argv[1:]):
            inbox = json.loads(run(binary,'thread','start','.','INBOX','--provider','piWorkflows',
                                   '--model','openai-codex/gpt-6.3-astra','--json'))['threadId']
            wait(lambda: states(inbox)==['completed'])
            cfg = register(inbox)
        if not sys.argv[1:] or any(x.startswith('issue-') and x != 'issue-preview' for x in sys.argv[1:]):
            # Initialize the same receiving journal the deployed timer uses.
            env_id = cfg['environmentId']
            packet = dict(id=reports['identity'](env_id,'fixture','test'), thread='fixture',
                          environment=env_id, topic='test', run=None, draft='fixture', finding='example')
            reports['receive'](home/'.t3',support,cfg['inbox'],env_id,[packet])
        cases = sys.argv[1:] or ['stop','tool','cancel','wake','steer','fail','busy','tamper','missing','queued-stop','revoke','snapshot','write','unchecked',
            'unrelated','rerun','repeat','late','stop-reopen','queue-reopen','parent-death','legacy-parent','death','death-tool','server','server-result','server-tool',
            'identity','queued-owner','duplicate','wake-stop','restart-wake','publication','overlap','no-retry','stop-before',
            'route-disabled','route-missing','route-wrong','route-effort','bad-copy','claimed','wrong-opener','wrong-send','issue-preview',
            'issue-file','issue-self','issue-stop','issue-cancel','issue-prepared-stop','issue-steer','issue-quote','issue-index','issue-raw','issue-unchecked',
            'issue-moved','issue-recurse','issue-write','history']
        results = []
        for i,k in enumerate(cases):
            # T3 keeps idle Pi sessions alive. Drain only the disposable
            # server between groups, retaining the DB and every final check.
            if i and (i % 8 == 0 or k == 'history'):
                server.terminate()
                server.wait(10)
                launch()
            results.append(case(k))
        for p,c,k in results:
            if c is None:
                continue
            presentation(p,c,k)
            stopped = k in ('stop','tool','cancel','queued-stop','stop-reopen','queue-reopen','issue-stop','issue-cancel','issue-prepared-stop','issue-preview')
            assert len(records(p,'wake')) == int(not stopped), k
            if stopped and k not in ('queued-stop','queue-reopen','issue-prepared-stop','issue-preview'):
                assert not records(c,'released')
        print('PASS')
    except Exception:
        print('events',events()[-15:])
        if (home/'pi.log').exists():
            print((home/'pi.log').read_text()[-1400:])
        if 'db' in globals():
            print(list(db.execute("select json_extract(payload_json,'$.delegatedCompletion') from orchestration_v2_projection_runs"))[-3:])
            print(list(db.execute('select status from orchestration_v2_projection_runs'))[-10:])
            print(list(db.execute('select status,completion_delivery_state from orchestration_v2_projection_subagents'))[-3:])
        raise
    finally:
        if server.poll() is None:
            os.killpg(server.pid,signal.SIGTERM)
            try:
                server.wait(6)
            except subprocess.TimeoutExpired:
                os.killpg(server.pid,signal.SIGKILL)
                server.wait()
