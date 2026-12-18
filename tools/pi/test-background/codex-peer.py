"""A scripted Codex app-server for the disposable T3 provider-switch test only."""
import json
import os
from pathlib import Path
import sys
import time
import uuid

home = Path.home()
assert str(home) == os.environ['QQ_PI_DISPOSABLE'] and Path(os.environ['T3CODE_HOME']) == home/'.t3'
if '--version' in sys.argv:
    print('codex-cli 0.156.1')
    sys.exit()
if 'exec' in sys.argv:
    # The real advisor driver calls this isolated executable instead of Codex.
    assert 'gpt-6.3-astra' in sys.argv and 'model_reasoning_effort="high"' in sys.argv
    assert '--sandbox' in sys.argv and 'read-only' in sys.argv and 'app-server' not in sys.argv
    assert any(arg.endswith('art-advisor.md"') for arg in sys.argv)
    packet = json.load(sys.stdin)
    assert packet['standing_checks_for_this_draft'] == ['WORDS-SHARED','ADVISOR-ONLY']
    session_id = sys.argv[sys.argv.index('resume')+1] if 'resume' in sys.argv else str(uuid.uuid4())
    with (home/'reviewed').open('a') as f:
        print(json.dumps(packet), file=f)
    draft = packet['draft']
    if draft == 'STOP fixture':
        import signal
        signal.alarm(10)
        with (home/'release').open() as pipe:
            (home/'in-review').touch()
            pipe.read(1)
        (home/'released').touch()
    if 'use from hand' in draft:
        answer = {'check':'Say play from hand. Keep the choice optional.'}
    elif 'Tested in both seats.' in draft:
        assert 'You may play from hand.\nPrompt: Play now or pass?\n' in draft
        answer = {'reconsider':'Question the timing before publishing.'}
    else:
        answer = {'ready':'Verified the correction.'} if 'ready' in packet['response_format'] else {'proceed':'Checked.'}
    Path(sys.argv[sys.argv.index('-o')+1]).write_text(json.dumps(answer))
    print(json.dumps({'type':'thread.started','thread_id':session_id}))
    print(json.dumps({'type':'turn.completed'}))
    sys.exit()
assert 'app-server' in sys.argv
root = str(home/'projects/cgx')
model = 'gpt-6.3-astra'
effort = sys.argv[1]


def emit(**fields):
    print(json.dumps(fields), flush=True)


def session(native):
    return home/('original-' + str(uuid.UUID(native)))


def respond(q, **result):
    emit(id=q['id'], result=result)


def answer(q, p):
    native, turn_id = p['threadId'], str(uuid.uuid4())
    turn = dict(id=turn_id, items=[], itemsView='notLoaded', status='inProgress', error=None,
                startedAt=None, completedAt=None, durationMs=None)
    respond(q, turn=turn)
    emit(method='turn/started', params=dict(threadId=native, turn=turn))

    def item(**data):
        data['id'] = str(uuid.uuid4())
        emit(method='item/completed', params=dict(threadId=native, turnId=turn_id, item=data,
                                                  completedAtMs=int(time.time()*1000)))

    if 'Compare the two samples.' in json.dumps(p['input']):
        for i in range(8):  # Put the old choice past the first activity page.
            item(type='agentMessage', text=f'Synthetic prelude {i}', phase='commentary', memoryCitation=None)
    if 'ORIGINAL-PICK' in json.dumps(p['input']):
        # More than the handoff budget AND the list of omitted IDs. No command runs.
        for i in range(48):
            item(type='agentMessage', text=f'Synthetic comparison {i}: ' + 'datum '*500,
                 phase='commentary', memoryCitation=None)
    if 'CORRECTED-PICK' in json.dumps(p['input']):
        item(type='commandExecution', command='cat unrelated.txt', cwd=root, status='completed',
             processId='1', source='unifiedExecStartup', exitCode=0, durationMs=1, commandActions=[],
             aggregatedOutput='TOOL-QUOTE: use the rejected sample.')
    item(type='agentMessage', text='Codex fixture complete.', phase='final_answer', memoryCitation=None)
    turn['status'] = 'completed'
    emit(method='turn/completed', params=dict(threadId=native, turn=turn))


for line in sys.stdin:
    q = json.loads(line)
    method, p = q.get('method'), q.get('params') or {}
    if 'id' not in q:
        continue
    if method == 'initialize':
        respond(q, userAgent='mock/0.156.1', codexHome=str(home/'.codex'), platformFamily='unix', platformOs='linux')
    elif method == 'account/read':
        respond(q, account=dict(type='apiKey'), requiresOpenaiAuth=False)
    elif method in ('model/list','skills/list'):
        respond(q, data=[])
    elif method == 'config/read':
        respond(q, config={}, origins={})
    elif method in ('thread/start','thread/resume'):
        native = p['threadId'] if method == 'thread/resume' else str(uuid.uuid4())
        journal = session(native)
        if method == 'thread/start':
            journal.touch(exist_ok=False)
        assert journal.exists()
        thread = dict(id=native, sessionId=native, cwd=root, path=str(journal), historyMode='legacy',
                      modelProvider='openai', ephemeral=False, preview='', createdAt=1, updatedAt=1, recencyAt=1,
                      status=dict(type='idle'), cliVersion='0.156.1', source='vscode', turns=[],
                      canAcceptDirectInput=True, model=model, reasoningEffort=effort, originator='fixture',
                      environments=[dict(environmentId='local',cwd=root,runtimeWorkspaceRoots=[root])],
                      projectId=None, extra=None, forkedFromId=None, parentThreadId=None, section=None,
                      sectionEnteredAt=None, threadSource=None, agentNickname=None, agentRole=None,
                      gitInfo=None, name=None, daybreakEnabled=None)
        respond(q, thread=thread, model=model, reasoningEffort=effort, modelProvider='openai', serviceTier='default',
                activePermissionProfile=None, disabledPluginIds=[],
                cwd=root, runtimeWorkspaceRoots=[root], instructionSources=[], approvalPolicy='never',
                approvalsReviewer='user', sandbox=dict(type='dangerFullAccess'), multiAgentMode='explicitRequestOnly')
    elif method in ('thread/inject_items', 'turn/start'):
        with session(p['threadId']).open('a') as f:
            print(json.dumps([method, p.get('model'), p.get('effort'), p.get('input',p.get('items'))]), file=f)
        if method == 'turn/start':
            answer(q,p)
        else:
            respond(q)
    elif method == 'thread/unsubscribe':
        respond(q, status='unsubscribed')
        emit(method='thread/closed', params=dict(threadId=p['threadId']))
    elif method == 'thread/name/set':
        respond(q)
    else:
        emit(id=q['id'], error=dict(code=-32601, message='Not implemented in fixture'))
