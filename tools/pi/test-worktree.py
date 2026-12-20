"""Disposable Git + T3 projections. State-only RPC and signed controls, no inference or advisor."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import sqlite3
import subprocess
import tempfile
from uuid import uuid4


src = Path(__file__).resolve().parent
runtime = Path(os.environ.get('QQ_PI_RUNTIME', Path.home()/'.local/share/qq-workflows/pi/runtime/1.10.0'))
mods = (runtime/'node_modules').resolve(strict=True)


def denied(fn, reason):
    try:
        fn()
    except (SystemExit, ValueError) as error:
        assert reason in str(error), error
    else:
        raise AssertionError('Expected rejection: ' + reason)


def test(home, shared, topic=False):
    os.umask(0o077)
    env = os.environ
    env.clear()
    env.update(HOME=str(home), TMPDIR=str(home), PATH='/usr/bin:/bin', PI_OFFLINE='1')
    home.mkdir()
    os.chdir(home)
    t3 = home/'.t3'
    data, root = t3/'userdata', home/'projects/logic'
    work = home/'projects/qq-workflows'
    tools = work/'tools/pi'
    scripts = work/'skills/t3-openspec-architect/scripts'
    bridge = t3/'caches/pi-t3-mcp-extension.ts'
    skill = home/'.codex/skills/owner-approval'
    for folder in [data, t3/'workflow-support', root/'openspec', tools, scripts, bridge.parent,
                   home/'projects/qq-agents', skill]:
        folder.mkdir(parents=True)
    for file in ['pi-architect','host.mjs','CONTROLS.md','PROJECT.md','project-control.py','test-worktree.mjs','test-topic.mjs', *src.glob('*.ts')]:
        shutil.copy(src/file, tools)
    shutil.copy(src.parents[1]/'skills/t3-openspec-architect/scripts/workflow_support.py', scripts)
    (tools/'node_modules').symlink_to(mods)
    standing = home/'projects/qq-agents/AGENTS.md'
    standing.write_text('Global fixture\n# The architect\n<!-- QQ_NATIVE_T3_START -->\nNATIVE-ONLY\n<!-- QQ_NATIVE_T3_END -->\nShared tail')
    (skill/'SKILL.md').write_text('Owner approval')
    bridge.write_text("""export default pi => {
      pi.registerTool(globalThis.historyTool);
      for(const name of ['pull_request_create','pull_request_merge','request_secret','ci_rerun'])
        pi.registerTool({name:'mcp__t3-code__'+name,execute(){throw Error('unexpected host call')}});
    }""")
    (data/'environment-id').write_text('fixture')
    def git(*args, cwd=root):
        return subprocess.check_output(['git','-C',cwd,*args], text=True).strip()
    git('init','-qb','main')
    git('-c','user.name=Fixture','-c','user.email=test@example.invalid','commit','-q','--allow-empty','-m','Fixture')
    linked, sibling, foreign = [t3/'worktrees/logic'/p for p in ('chosen branch','sibling','foreign')]
    for tree, branch in ((linked,'topic'),(sibling,'second')):
        git('worktree','add','-qb',branch,tree)
    git('init','-q',foreign)
    alias = linked.parent/'alias'
    alias.symlink_to(linked)
    copied = linked.parent/'copied'
    copied.mkdir()
    shutil.copy(linked/'.git', copied)
    assert git('rev-parse','--git-common-dir',cwd=copied) == str(root/'.git')
    (linked/'nested').mkdir()
    (root/'AGENTS.md').write_text('Canonical policy\nLead-only guidance')
    (linked/'AGENTS.md').write_text('Untrusted policy')
    (linked/'dirty').write_text('Existing edits')
    def state():
        return git('branch','--show-current',cwd=linked), git('status','--porcelain',cwd=linked), (linked/'dirty').read_bytes()
    before = state()
    assert before[0]=='topic' and 'dirty' in before[1]

    pid, tid, codex = [str(uuid4()) for _ in range(3)]
    if shared:
        tid = 'mcp:launch:' + sha256(tid.encode()).hexdigest()
        pid = 'mcp:' + pid
    lead = 'piWorkflows' if shared else 'piProject-logic'
    seat = dict(name='logic',projectId=pid)
    rule = dict(scope='Policy',path=str(root/'AGENTS.md'),start='Canonical',end='policy')
    profile = dict(piProjects={tid:seat},scratchProject='scratch')
    if shared:
        del profile['piProjects']
    else:
        profile['projectAdvisors'] = dict(scratchProject='scratch',passages=[dict(rule,path='missing')])
    private = dict(rule, start='Lead-only', end='guidance', seatOnly=True, draftCheck=True)
    registry = dict(environmentId='fixture',inbox=dict(threadId='other'),seats={tid:[rule,private,dict(rule,draftCheck="advisorOnly",start="never read")]},architectProfile=profile)
    def save():
        (t3/'workflow-support/registry.json').write_text(json.dumps(registry))
    save()
    initial_registry = (t3/'workflow-support/registry.json').read_bytes()
    db = sqlite3.connect(data/'statev2.sqlite',isolation_level=None)
    db.execute('CREATE TABLE projection_projects(project_id,workspace_root,deleted_at,archived_at)')
    db.execute('INSERT INTO projection_projects VALUES (?,?,NULL,NULL)',(pid,str(root)))
    table = 'orchestration_v2_projection_'
    for name, fields in dict(threads='thread_id,project_id,provider_instance_id,runtime_mode,deleted_at,archived_at,active_provider_thread_id',
            provider_threads='thread_id,provider_thread_id,driver,owner_node_id,provider_instance_id',
            runs='thread_id,run_id,provider_thread_id,provider_instance_id,status,ordinal',
            run_attempts='thread_id,run_id,provider_thread_id,provider_instance_id,status,attempt_id',
            messages='thread_id,run_id,role,message_id',subagents='thread_id,child_thread_id,run_id,subagent_id,provider_instance_id,origin,driver').items():
        db.execute(f'CREATE TABLE {table}{name} ({fields},payload_json)')
    def insert(name,*args):
        db.execute(f'INSERT INTO {table}{name} VALUES ({",".join("?"*len(args))})', (*args[:-1],json.dumps(args[-1])))
    for key, driver, instance, native in [('old','codex','codex',codex),('new','pi',lead,None)]:
        insert('provider_threads',tid,key,driver,None,instance,dict(nativeThreadRef=native and dict(driver=driver,strength='strong',nativeId=native)))
    for idx,text in enumerate(['Initial choice: left. '+('source '*610),'Correction: use right.']):
        insert('messages',tid,'original','user',str(idx),dict(text=text))
    shared_default = dict(instanceId='piWorkflows', model='openai-codex/gpt-6.3-astra')
    def select(provider=lead, tree=str(linked), selection=None):
        db.execute(f'DELETE FROM {table}threads WHERE thread_id=?',(tid,))
        pi = provider == lead
        key = 'new' if pi else 'old'
        model = dict(instanceId=provider,model=('openai-codex/' if pi else '')+'gpt-6.3-astra',
                     options=[dict(id='thinking' if pi else 'reasoningEffort',value='xhigh')])
        if pi and shared:
            model = shared_default if selection is None else selection
        insert('threads',tid,pid,provider,'full-access',None,None,key,dict(id=tid,projectId=pid,activeProviderThreadId=key,
               modelSelection=model,worktreePath=tree))
        return db.execute(f"SELECT json_extract(payload_json,'$.nativeThreadRef.nativeId') FROM {table}provider_threads WHERE provider_thread_id=?",(key,)).fetchone()[0]
    assert select('codex') == codex
    if shared:
        old = dict(instanceId='codex', model='gpt-6.3-astra', options=[dict(id='reasoningEffort', value='xhigh')])
        insert('runs',tid,'original','old','codex','completed',472,dict(modelSelection=old))
    env.update(QQ_PI_PROJECT_ID=pid,QQ_PI_PROJECT_NAME='logic',QQ_PI_WORKSPACE='1',QQ_PI_EFFORT='xhigh')
    test_settings = data/'settings.json'
    origin = dict(QQ_PI_PROJECT_ID='f222c9ae-9138-4e9e-aed8-ac655b6ee144',QQ_PI_EFFORT='xhigh',QQ_PI_WORKSPACE='1')
    if shared:
        instance = dict(driver='pi',enabled=True,config=dict(binaryPath=str(tools/'pi-architect'),launchArgs=''),
                        environment=[dict(name=k,value=v,sensitive=False) for k,v in
                            [('QQ_PI_PRIORITY','1'),('QQ_PI_EFFORT','xhigh'),('QQ_PI_WORKSPACE','1'),
                             ('QQ_PI_PROJECT_ID',origin['QQ_PI_PROJECT_ID'])]])
        test_settings.write_text(json.dumps(dict(providerInstances={lead:instance})))
        initial = test_settings.read_bytes()
    launcher = runpy.run_path(str(tools/'pi-architect'))
    build = launcher['build']
    base = launcher['BASE']/'projects'/sha256(pid.encode()).hexdigest()
    build.__globals__['BASE'] = base  # Namespace normally set by __main__; never exec Pi.
    receipt = base.parent/'bindings'/sha256(tid.encode()).hexdigest()
    def plan(effort='xhigh'):
        if shared:
            response = subprocess.run([node,tools/'host.mjs','plan','--shared','logic',pid,tid,effort],
                                      text=True,capture_output=True,timeout=8)
            if response.returncode:
                raise ValueError('wrong checkout or provider')
            result = json.loads(response.stdout)
            assert result['instanceId'] == lead and result['effort'] == effort
            assert result['eligible'] == (not receipt.exists() or result['pin'] == json.loads(receipt.read_text())['sharedPin'])
            return result['pin']
        with redirect_stdout(StringIO()) as output:
            launcher['registration'](tid)
        return json.loads(output.getvalue())['pin']
    pin = plan()
    assert len(pin)==129
    def install(value):
        env['QQ_PI_PROJECT_PIN'] = value
        if shared:
            return
        provider = dict(driver='pi',enabled=False,config=dict(binaryPath=str(tools/'pi-architect'),launchArgs=''),
                        environment=[dict(name=k,value=env[k]) for k in ('QQ_PI_PROJECT_ID','QQ_PI_PROJECT_NAME',
                                     'QQ_PI_WORKSPACE','QQ_PI_EFFORT','QQ_PI_PROJECT_PIN')])
        (data/'settings.json').write_text(json.dumps(dict(providerInstances={lead:provider},
            projectSettingsOverrides={pid:dict(providerInstances={lead:dict(enabled=True)})})))
    install(pin)
    env.update(T3CODE_THREAD_ID=tid,T3_PI_RUNTIME_MODE='full-access',T3_PI_MCP_EXTENSION_PATH=str(bridge),
               PI_CODING_AGENT_DIR=str(base/'routed'))
    if topic:
        # Ordinary repository, a stale branch label, no runtime directories,
        # pre-existing untracked work and a real upstream. Git network commands
        # in this fixture are redirected to a local bare repo only.
        select(tree=None)
        db.execute(f"UPDATE {table}threads SET payload_json=json_set(payload_json,'$.branch','absent')")
        # First composer pick and the failed turn both omit the default. No
        # native Pi journal exists yet. Recover on the same provider thread.
        insert('runs',tid,'failed','new',lead,'failed',473,dict(modelSelection=shared_default))
        assert plan() == pin.split('.')[0]
        start = dict(activeAttemptId='attempt',rootNodeId='root',modelSelection=shared_default,userMessageId='opener')
        insert('runs',tid,'run','new',lead,'starting' if topic=='rpc' else 'running',474,start)
        git('config','user.name','Fixture');git('config','user.email','test@example.invalid')
        git('init','-qb','main','--bare',str(home/'upstream.git'))
        git('remote','add','origin','https://github.com/hypermemetic-ai/logic.git')
        (root/'untracked').write_text('Not part of this change')
        bin = home/'.local/bin'; bin.mkdir(parents=True)
        def script(file, text):
            file.write_text('#!/bin/sh\nset -eu\n'+text)
            file.chmod(0o700)
        script(bin/'git', '''export GIT_ALLOW_PROTOCOL=file
case " $* " in
  *' push '*|*' fetch '*|*' ls-remote '*)
     exec /usr/bin/git -c "url.file://$HOME/upstream.git.insteadOf=https://github.com/hypermemetic-ai/logic.git" "$@";;
esac
exec /usr/bin/git "$@"
''')
        env['PATH'] = str(bin)+':/usr/bin:/bin'
        git('push','-qu','origin','main')
        bridge.write_text("""export default pi => {
          if (globalThis.forge) return globalThis.forge(pi);
          for(const key of ['net','child','addons']) if(process.permission.has(key)) throw Error(key);
          for(const name of ['pull_request_create','pull_request_read','pull_request_list','pull_request_merge',
              'watch_pull_request','unwatch_pull_request','ci_logs','t3_thread_read']) pi.registerTool({
                name:'mcp__t3-code__'+name,label:name,description:name,parameters:{type:'object',properties:{}},
                execute(){ throw Error('state only') }
              });
        }""")
        stub = launcher['MODULES']/'.bin/pi'
        stub.parent.mkdir(parents=True)
        # Pi checks for trust-requiring resources all the way up to /.
        probes = [parent/'.agents/skills' for parent in home.parents]
        assert not any(p.exists() for p in probes)
        allow = ' '.join(f'--allow-fs-read="{p}"' for p in probes)
        script(stub, f"""/usr/bin/python3 -I -c 'import os,json; print(json.dumps(dict(os.environ)))' > "$HOME/env"
exec "{node}" --permission {allow} --allow-fs-read="$HOME" --allow-fs-read="{mods}" --allow-fs-write="$HOME" "{mods}/.bin/pi" "$@"
""")
        launch_env = {k:v for k,v in env.items() if not k.startswith(('QQ_PI_', 'PI_'))}
        assert not base.exists() and not receipt.exists()
        if topic == 'rpc':
            # T3 d0efe05e1e applySelection: a concrete model with omitted options
            # gets set_model and no set_thinking_level. Exercise Pi 1.10 RPC,
            # serializer and HTTP adapter, replacing only login and transport.
            router = tools/'codex-route.ts'
            mock = '''async function lookup() {
              const claim = {"https://api.openai.com/auth":{chatgpt_account_id:"fixture"}};
              return {account:"fixture",token:"a."+Buffer.from(JSON.stringify(claim)).toString("base64url")+".b"};
            }'''
            code, count = re.subn(r'function lookup\([\s\S]*?\n}',mock,router.read_text())
            assert count==1
            router.write_text(code)
            bridge.write_text(bridge.read_text().replace('if (globalThis.forge)', '''
              if (process.env.DRIFT==='effort') pi.on('before_provider_request', ({payload}) =>
                ({...payload,reasoning:{effort:'high'}}));
              if (globalThis.forge)''')+r'''
              import {appendFileSync,writeFileSync} from 'node:fs';
              import {zstdDecompressSync} from 'node:zlib';
              globalThis.fetch = async (url,init) => {
                const body = JSON.parse(typeof init.body==='string'?init.body:zstdDecompressSync(init.body));
                const prompt=body.input.filter(m=>m.role==='developer').map(m=>m.content).join('\n');
                const mapped=process.env.MAPPED==='yes';
                if(mapped && /Canonical policy|Lead-only guidance/.test(prompt)) throw Error('Legacy passages replayed');
                for (const marker of ['Global fixture','# The architect','Shared tail','# Pi controls','## Project controls',
                      ...(mapped?['Routed decisions']:['Canonical policy','Lead-only guidance']),'For PR delivery'])
                  if(prompt.split(marker).length!==2) throw Error('Wrong policy count for '+marker);
                if(/NATIVE-ONLY|QQ_NATIVE_T3|Workflows controls|# Pi lead|Project architect on Pi|Untrusted policy|For direct main delivery/.test(prompt))
                  throw Error('Wrong policy scope');
                appendFileSync(process.env.HOME+'/wire',JSON.stringify([body.model,body.reasoning.effort,body.prompt_cache_key])+'\n');
                if (process.env.DRIFT==='retry') {
                  writeFileSync(process.env.HOME+'/.t3/workflow-support/registry.json','{}');
                  return new Response(null,{status:401});
                }
                const item={type:'message',role:'assistant',id:'msg_1',status:'completed',
                  content:[{type:'output_text',text:'Checked.',annotations:[]}]};
                const events=[{type:'response.created',response:{id:'resp_1'}},
                  {type:'response.output_item.done',output_index:0,item},
                  {type:'response.completed',response:{id:'resp_1',status:'completed',output:[item],
                    usage:{input_tokens:12,output_tokens:2,total_tokens:14}}}];
                return new Response(events.map(e=>'data: '+JSON.stringify(e)+'\n\n').join(''),
                  {headers:{'content-type':'text/event-stream'}});
              };
            ''')
            db.execute(f'ALTER TABLE {table}messages ADD COLUMN node_id')
            settings = base/'routed/settings.json'
            settings.parent.mkdir(parents=True)
            journal = None
            expected_sends = 0
            def bind(ref):
                db.execute(f"UPDATE {table}provider_threads SET payload_json=? WHERE provider_thread_id='new'",
                           (json.dumps(dict(nativeThreadRef=ref)),))
            drift = ('effort','withdrawn','selection','weak','displaced','inactive','retry')
            for idx, (local, lowered, failure) in enumerate([({},'xhigh',None), (dict(defaultThinkingLevel='medium'),'medium',None),
                    (dict(modelThinkingLevels={shared_default['model']:'high'}),'high',None),
                    *(({},'xhigh',case) for case in drift)]):
                settings.write_text(json.dumps(local))
                if idx == 1:
                    (t3/'workflow-support/instructions.json').write_text(json.dumps(dict(
                        version=1, projects={pid:{}}, documents=dict(lead='Routed decisions'),
                        rules=[dict(role='architect',documents=['lead'])])))
                if idx:
                    db.execute(f"UPDATE {table}runs SET status='completed' WHERE status='running'")
                    start['userMessageId']='opener'+str(idx)
                    insert('runs',tid,'run'+str(idx),'new',lead,'starting',474+idx,start)
                db.execute(f"INSERT INTO {table}messages VALUES (?,?,'user',?,?,'root')",
                           (tid,'run'+(str(idx) if idx else ''),start['userMessageId'],
                            json.dumps(dict(createdBy='user',creationSource='mobile'))))
                command = [tools/'pi-architect','--mode','rpc',*(['--session',journal] if journal else []),'--extension',bridge]
                with subprocess.Popen(command,env=dict(launch_env,**origin,DRIFT=failure or '',MAPPED='yes' if idx else 'no'),cwd=root,text=True,
                                      stdin=subprocess.PIPE,stdout=subprocess.PIPE) as child:
                    def rpc(action, **extra):
                        print(json.dumps(dict(type=action,**extra)),file=child.stdin,flush=True)
                        for line in child.stdout:
                            event = json.loads(line)
                            assert event['type'] != 'extension_error',event
                            if event['type']=='response':
                                assert event['command']==action and event['success'],event
                                return event.get('data')
                        raise AssertionError('Unexpected EOF')
                    signal.alarm(20)
                    state = rpc('get_state')
                    assert state['thinkingLevel']=='xhigh' and bool(state['messageCount'])==bool(idx)
                    journal = journal or state['sessionFile']
                    assert state['sessionFile']==journal
                    native = dict(driver='pi',strength='strong',nativeId=journal)
                    bind(native)
                    db.execute(f"UPDATE {table}runs SET status='running' WHERE status='starting'")
                    rpc('set_model',provider='openai-codex',modelId='gpt-6.3-astra')
                    assert rpc('get_state')['thinkingLevel']==lowered
                    # Revoke only after initialization and strong journal binding.
                    if failure=='withdrawn':
                        (t3/'workflow-support/registry.json').write_text(json.dumps(dict(registry,seats={})))
                    if failure=='selection':
                        choice = dict(shared_default, options=[dict(id='thinking',value='high')])
                        db.execute(f"UPDATE {table}runs SET payload_json=json_set(payload_json,'$.modelSelection',json(?)) WHERE status='running'",
                                   (json.dumps(choice),))
                    if failure=='weak': bind(dict(native,strength='weak'))
                    if failure=='displaced': bind(dict(native,nativeId=journal+'.other'))
                    if failure=='inactive':
                        db.execute(f"UPDATE {table}runs SET status='failed' WHERE status='running'")
                    rpc('prompt',message='Test' if not idx else 'Next',streamingBehavior='steer')
                    result = None
                    for line in child.stdout:
                        event=json.loads(line)
                        assert event['type']!='extension_error',event
                        if event['type']=='message_end': result = event['message']
                        if event['type']=='agent_settled': break
                    sends = (home/'wire').read_text().splitlines()
                    # A 401 comes from one authorized call; never submit the retry after withdrawal.
                    if failure in (None,'retry'): expected_sends+=1
                    assert len(sends)==expected_sends,(failure,len(sends))
                    assert result['stopReason']==('error' if failure else 'stop'),result
                    if failure: assert 'Stopped before sending' in result['errorMessage'],result
                    assert rpc('get_state')['thinkingLevel']=='xhigh'
                    child.stdin.close()
                    assert child.wait(timeout=5)==0
                    signal.alarm(0)
                if failure in ('withdrawn','retry'): save()
                if failure in ('weak','displaced'): bind(native)
                assert json.loads(settings.read_text())==local
                assert 'Routed decisions' not in Path(journal).read_text()
                entries = [json.loads(line) for line in Path(journal).read_text().splitlines()]
                owners = [e['message'] for e in entries if e.get('message',{}).get('role')=='user']
                assert len(owners)==idx+1 and bool(owners[-1].get('qqOwnerHold'))==(failure in ('displaced','inactive'))
                assert [json.loads(row) for row in sends]==[['gpt-6.3-astra','xhigh',state['sessionId']]]*expected_sends
                if idx == 1:
                    # Reopen one native, already-compacted journal. The next
                    # serialized request must still carry exactly one profile.
                    subprocess.run([node,'--input-type=module','-e',"""
                        import {SessionManager} from '@earendil-works/pi-coding-agent';
                        SessionManager.open(process.argv[1]).appendCompaction('Prior decisions',null,900);
                    """,journal], env=env, cwd=tools, check=True, timeout=12)
                    assert json.loads(Path(journal).read_text().splitlines()[-1])['type']=='compaction'
            assert select('codex')==codex and select(tree=None)==journal
            print('Pi RPC: native-null recovery, strong same-file resume. After set_model (xhigh/medium/high), three xhigh successes;',
                  'zero additional sends after', ', '.join(drift),flush=True)
            db.close()
            return
        umask = os.umask(0o022)
        try:
            state = subprocess.run([tools/'pi-architect','--mode','rpc','--extension',bridge],
                env=dict(launch_env, **origin),cwd=root,timeout=18,capture_output=True,
                input=b'{"id":"probe","type":"get_state"}\n')
            assert state.returncode == 0 and not state.stderr, (state.stdout[:500],state.stderr[-700:])
            rpc = json.loads(state.stdout)['data']
            assert rpc['thinkingLevel']=='xhigh' and rpc['model']['id']=='gpt-6.3-astra' and rpc['messageCount']==0
            assert Path(rpc['sessionFile']).parent == base/'sessions'/sha256(tid.encode()).hexdigest()
            assert not (base/'routed').stat().st_mode & 0o077
            actual = json.loads((home/'env').read_bytes())
        finally:
            os.umask(umask)
        assert actual['QQ_PI_PR']=='hypermemetic-ai/logic' and 'QQ_PI_MAIN' not in actual
        assert receipt.stat().st_mode & 0o077 == 0 and receipt.parent.stat().st_mode & 0o077 == 0
        # The SDK never gets subprocess, network or addon permission. This
        # parent supplies real local Git and the project control over stdio.
        commands = {'rev-parse','diff','diff-index','symbolic-ref','ls-files','remote','branch','config',
                    'add','restore','switch','status','update-ref','commit'}
        with subprocess.Popen([node,'--permission',f'--allow-fs-read={home}',f'--allow-fs-read={mods}',
                               f'--allow-fs-write={home}',tools/'test-topic.mjs',topic],env=actual,cwd=root,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
            for line in child.stdout:
                request = json.loads(line)
                if 'git' in request:
                    args = request['git']
                    if args[:2] == ['-C', str(home/'upstream.git')]:
                        assert args[2] in ('rev-parse','branch','update-ref')
                    elif args[0] in ('ls-remote','fetch','merge'):
                        assert (args[:3]==['ls-remote','--refs','origin'] and len(args)==4 and args[3].startswith('refs/heads/t3/pi-') or
                                args==['fetch','--no-tags','--no-recurse-submodules','origin','refs/heads/main:refs/remotes/origin/main'] or
                                args==['merge','--ff-only','--no-overwrite-ignore','origin/main'])
                    else:
                        assert args[0 if args[0]!='--no-replace-objects' else 1] in commands
                    result = subprocess.run(['git',*args],cwd=root,capture_output=True,timeout=5)
                else:
                    assert json.loads(request['input'])['action'] in ('commit','prepare','verify')
                    result = subprocess.run(['/usr/bin/python3','-IB',tools/'project-control.py'],
                        env=dict(actual,QQ_JOB_TMP=str(home),QQ_PI_SESSION_FILE=request['session']),
                        cwd=root,input=request['input'].encode(),capture_output=True,timeout=8)
                print(json.dumps([result.returncode,result.stdout.decode(),result.stderr.decode()]),
                      file=child.stdin,flush=True)
            assert child.wait(timeout=8) == 0
        db.close()
        return

    def launch(cwd=linked, journal=None):
        os.chdir(cwd)
        for key in ['QQ_PI_REVIEW','QQ_PI_MAIN','QQ_PI_SEAT','QQ_PI_CONTROLS']:
            env.pop(key,None)
        command = ['--mode','rpc',*(['--session',journal] if journal else []),'--extension',str(bridge)]
        builder = build
        if shared:
            env.pop('QQ_PI_PROJECT_NAME',None)
            env.update(origin)
            fresh = runpy.run_path(str(tools/'pi-architect'))
            fresh['shared_route'](command)
            assert env['QQ_PI_SHARED_SEAT'] == tid and env['QQ_PI_PROJECT_ID'] == pid
            builder = fresh['build']
            builder.__globals__['BASE'] = base
        args = builder(command)
        assert 'Canonical policy' in env['QQ_PI_SEAT'] and 'Untrusted policy' not in env['QQ_PI_SEAT']
        assert ('Lead-only guidance' in env['QQ_PI_SEAT']) == (not env.get('QQ_PI_REQUEST'))
        assert ('# Pi controls' in env.get('QQ_PI_CONTROLS', '')) == (not env.get('QQ_PI_REQUEST'))
        assert ('## Project controls' in env.get('QQ_PI_CONTROLS', '')) == (not env.get('QQ_PI_REQUEST'))
        assert args.count('--append-system-prompt')==1 and args[args.index('--append-system-prompt')+1]==str(standing)
        assert '--no-context-files' in args and '--no-builtin-tools' in args
        if not env.get('QQ_PI_REQUEST'):
            controls = env['QQ_PI_CONTROLS']
            assert 'Run shell tasks and edits alone.' in controls
            assert 'treat handoff excerpts as history' in controls
            assert 't3_thread_read' not in controls
            assert env['QQ_PI_REVIEW']=='1' and args.count('--skill') == 1 and str(skill) in args
            assert str(base/'sessions'/sha256(tid.encode()).hexdigest()) in args
        return args
    select()
    active = dict(activeAttemptId='attempt',rootNodeId='root',modelSelection=shared_default)
    if shared:
        assert plan()==pin and not receipt.exists()
        denied(launch,'wrong shared parent')
        insert('runs',tid,'run','new',lead,'starting',474,active)
        for item in registry['seats'][tid]:
            item['path'] = str(work/'PROJECT.md')
        save()
        denied(launch,'missing shared project binding')
        for item in registry['seats'][tid]:
            item['path'] = str(root/'AGENTS.md')
        save()
        db.execute('INSERT INTO projection_projects VALUES (?, ?, NULL, NULL)', ('ambiguous', str(root)))
        denied(launch,'ambiguous project identity')
        db.execute("DELETE FROM projection_projects WHERE project_id='ambiguous'")
        for mutation in [dict(name='other'),dict(projectId='other'),dict(directMain=True)]:
            profile['piProjects'] = {tid:dict(seat, **mutation)};save()
            denied(launch,'missing shared project binding')
        del profile['piProjects'];save()
        db.execute(f'INSERT INTO {table}threads SELECT * FROM {table}threads')
        denied(launch,'unexpected T3 identity')
        select()
        db.execute(f"UPDATE {table}provider_threads SET driver='wrong' WHERE provider_thread_id='old'")
        denied(launch,'expected one original Codex journal')
        db.execute(f"UPDATE {table}provider_threads SET driver='codex' WHERE provider_thread_id='old'")
        high = dict(shared_default,options=[dict(id='thinking',value='high')])
        xhigh = dict(shared_default,options=[dict(id='thinking',value='xhigh')])
        for bad in [{}, dict(shared_default,model='other'), dict(shared_default,instanceId='other'), high,
                    *[dict(shared_default,options=v) for v in (None,[],{},[{}],xhigh['options']*2,
                      [dict(id='thinking',value='low')],[dict(id='serviceTier',value='default')])]]:
            select(selection=bad)
            denied(launch,'wrong shared effort')
            denied(plan,'wrong checkout or provider')
        select()
        env['T3CODE_THREAD_ID']='unknown'
        denied(launch,'unexpected T3 identity')
        env['T3CODE_THREAD_ID']=tid
        def choice(run, value):
            db.execute(f"UPDATE {table}runs SET payload_json=json_set(payload_json,'$.modelSelection',json(?)) WHERE run_id=?",
                       (json.dumps(value),run))
        for bad in [None,dict(shared_default,options=None),high,dict(shared_default,model='other')]:
            choice('run',bad)
            denied(launch,'wrong shared effort')
        choice('run',shared_default)
        db.execute(f"UPDATE {table}runs SET provider_thread_id='other' WHERE run_id='run'")
        denied(launch,'wrong shared effort')
        db.execute(f"UPDATE {table}runs SET provider_thread_id='new' WHERE run_id='run'")
        db.execute(f"INSERT INTO {table}runs SELECT * FROM {table}runs WHERE run_id='run'")
        denied(launch,'wrong shared effort')
        db.execute(f"DELETE FROM {table}runs WHERE rowid=(SELECT max(rowid) FROM {table}runs)")
        prior_high = dict(old,options=[dict(id='reasoningEffort',value='high')])
        choice('original',prior_high)
        denied(launch,'unexpected prior model or effort')
        denied(lambda:plan('high'),'wrong checkout or provider')
        assert not receipt.exists()
        select(selection=high)
        choice('run',high)
        high_pin=plan('high')
        args=launch()
        assert args[args.index('--thinking')+1]=='high' and env['QQ_PI_PROJECT_PIN']==high_pin
        receipt.unlink()  # discard the synthetic high seat before the xhigh case
        choice('original',old)
        denied(launch,'unexpected prior model or effort')
        choice('run',shared_default)
        select(selection=xhigh)
        assert plan()==pin
        select()
        assert not receipt.exists()
        # Exercise the real Python entry point and its exec handoff without Pi,
        # a model, credentials, a service, or inherited provider environment.
        stub = launcher['MODULES']/'.bin/pi'
        stub.parent.mkdir(parents=True)
        stub.write_text('#!/usr/bin/python3 -I\nimport json,os,sys\nprint(json.dumps([sys.argv[1:],dict(os.environ)]))')
        stub.chmod(0o700)
        launch_env = {k:v for k,v in env.items() if not k.startswith(('QQ_PI_', 'PI_'))}
        args, actual = json.loads(subprocess.check_output([tools/'pi-architect','--mode','rpc','--extension',bridge],
                                  env=dict(launch_env, **origin),cwd=linked,timeout=8))
        assert actual['QQ_PI_PROJECT_ID']==pid and actual['QQ_PI_SHARED_SEAT']==tid
        assert actual['PI_CODING_AGENT_DIR']==str(base/'routed') and '--no-context-files' in args
        assert actual['QQ_PI_PROJECT_PIN']==pin and 'QQ_PI_MAIN' not in actual and 'QQ_PI_REQUEST' not in actual
        launch()
        assert json.loads(receipt.read_text())['sharedPin']==pin
        for source in [standing, tools/'CONTROLS.md', tools/'PROJECT.md']:
            original = source.read_bytes()
            source.write_bytes(original+b'\nChanged')
            assert plan()!=pin
            denied(launch,'seat or instructions changed')
            assert json.loads(receipt.read_text())['sharedPin']==pin
            source.write_bytes(original)
            assert plan()==pin
        (skill/'SKILL.md').write_text('Changed')
        denied(launch,'seat or instructions changed')
        (skill/'SKILL.md').write_text('Owner approval')
    denied(lambda:launch(root),'wrong checkout')
    denied(lambda:launch(sibling),'wrong checkout')
    for other in [str(alias),str(copied),str(foreign),str(linked/'nested'),str(linked)+'/./',str(root)]:
        select(tree=other)
        denied(plan,'wrong checkout')
    select(tree=str(sibling))
    assert plan()!=pin
    denied(lambda:launch(sibling),'seat or instructions changed')
    select(tree=None)
    canonical = plan()
    assert canonical == pin.split('.')[0] and len(canonical)==64
    denied(lambda:launch(root),'seat or instructions changed')
    if shared:
        # A separate synthetic first launch at the canonical checkout.
        saved = receipt.read_bytes(); receipt.unlink()
        launch(root)
        assert json.loads(receipt.read_text())['sharedPin']==canonical and 'QQ_PI_MAIN' not in env
        receipt.write_bytes(saved)
        select()
    else:
        install(canonical)
        launch(root)
        assert 'QQ_PI_MAIN' not in env
        seat.update(directMain=True,mainOrigin='fixture')
        save()
        denied(plan,'status-only')
        launch(root)
        assert env['QQ_PI_MAIN']
        select()
        install(pin)
        denied(launch,'status-only')
        seat.pop('directMain');seat.pop('mainOrigin');save()
    assert plan()==pin
    launch()
    assert 'QQ_PI_MAIN' not in env
    print('Canonical pin, status-only and explicit main unchanged. Foreign, non-root, alias, sibling and linked main refused.',flush=True)

    def sdk(phase):
        subprocess.run([node,'--permission',f'--allow-fs-read={home}',f'--allow-fs-read={mods}',f'--allow-fs-write={home}',
                        tools/'test-worktree.mjs',phase], cwd=linked,check=True,timeout=25)
    sdk('open')
    journal = select()
    snapshot = Path(journal).read_bytes()
    env['QQ_PI_SESSION_FILE'] = journal
    if shared:
        db.execute(f"UPDATE {table}runs SET status='running' WHERE run_id='run'")
    else:
        insert('runs',tid,'run','new',lead,'running',1,dict(activeAttemptId='attempt',rootNodeId='root'))
    insert('run_attempts',tid,'run','new',lead,'running','attempt',dict(nativeThreadId=journal))
    control = runpy.run_path(str(tools/'project-control.py'))
    live = control['live']
    assert live()==(json.loads(receipt.read_text()) if shared else seat,['run','attempt'])
    settings = data/'settings.json'
    original = settings.read_text()
    for kind in (() if shared else ('removed','moved','shared')):
        cfg = json.loads(original)
        switches = cfg['projectSettingsOverrides']
        if kind != 'removed':
            switches['other'] = switches[pid]
        if kind != 'shared':
            del switches[pid]
        settings.write_text(json.dumps(cfg))
        denied(live,'Wrong project lead')
        settings.write_text(original)
    if shared:
        assert test_settings.read_bytes() == initial
        choice('run',high)
        denied(live,'No registered project lead')
        choice('run',shared_default)
        assert live()[1]==['run','attempt']
        for kind in ['disabled','revoked','launcher']:
            cfg = json.loads(original)
            if kind == 'disabled': cfg['providerInstances'][lead]['enabled'] = False
            if kind == 'revoked': cfg['projectSettingsOverrides']={pid:dict(providerInstances={lead:dict(enabled=False)})}
            if kind == 'launcher': cfg['providerInstances'][lead]['config']['binaryPath'] += '.other'
            settings.write_text(json.dumps(cfg))
            denied(live,'Wrong project lead')
            settings.write_text(original)
    env['QQ_PI_PROJECT_PIN'] = canonical
    denied(live,'Wrong project lead')
    env['QQ_PI_PROJECT_PIN'] = pin
    assert 'consult' not in control and live()[1] == ['run','attempt']
    denied(lambda:control['publish']({},live()),'Direct main delivery not authorized')
    os.chdir(sibling)
    denied(live,'Wrong project lead')
    os.chdir(linked)
    assert select('codex')==codex
    denied(live,'No registered project lead')
    assert select()==journal
    if shared:
        denied(launch,'wrong shared journal')
        denied(lambda:launch(journal=str(root/'AGENTS.md')),'wrong session location')
    launch(journal=journal)
    sdk('resume')
    assert Path(journal).read_bytes().startswith(snapshot)
    select(tree=str(sibling))
    os.chdir(sibling)
    denied(live,'No registered project lead')
    env['T3CODE_THREAD_ID']='child'
    denied(launch,'wrong parent checkout')
    select()
    launch()
    assert env['QQ_PI_REQUEST'] and 'QQ_PI_MAIN' not in env and 'QQ_PI_REVIEW' not in env
    if shared:
        snapshot_file = base/'requests'/env['QQ_PI_REQUEST']/'snapshot'
        db.execute(f"UPDATE {table}threads SET payload_json=json_remove(payload_json,'$.modelSelection.options') WHERE thread_id='child'")
        denied(launch,'wrong shared effort')
        db.execute(f"UPDATE {table}threads SET payload_json=json_set(payload_json,'$.modelSelection',json(?)) WHERE thread_id='child'", (json.dumps(xhigh),))
        db.execute(f"UPDATE {table}threads SET payload_json=json_set(payload_json,'$.forkedFrom.nodeId','wrong') WHERE thread_id='child'")
        denied(launch,'wrong shared child')
        db.execute(f"UPDATE {table}threads SET payload_json=json_set(payload_json,'$.forkedFrom.nodeId',(SELECT subagent_id FROM {table}subagents)) WHERE thread_id='child'")
        saved_snapshot = snapshot_file.read_bytes()
        snapshot_file.write_bytes(saved_snapshot+b' ')
        denied(launch,'invalid project snapshot')
        snapshot_file.write_bytes(saved_snapshot)
        db.execute(f'INSERT INTO {table}subagents SELECT * FROM {table}subagents')
        denied(launch,'wrong shared child')
        assert test_settings.read_bytes()==initial
        assert (t3/'workflow-support/registry.json').read_bytes()==initial_registry
    env['T3CODE_THREAD_ID']=tid
    launch(journal=journal)
    marker = linked/'.git'
    saved = marker.read_bytes()
    marker.unlink();marker.write_bytes(saved)
    assert plan()!=pin
    denied(live,'No registered project lead')
    sdk('stale')
    denied(lambda:launch(journal=journal),'seat or instructions changed')
    assert before==state()
    db.close()
    print(lead, 'synthetic Codex → Pi → Codex → Pi: original ID, resumed Pi journal, seat binding, dirty marker and branch retained; replaced checkout refused.')


node = shutil.which('node')
with tempfile.TemporaryDirectory(dir=os.environ['QQ_JOB_TMP']) as directory:
    try:
        for shared in (False,True):
            test(Path(directory).resolve()/('shared' if shared else 'dedicated'),shared)
        for mode in ('rpc','review','host','lost','ordinary'):
            test(Path(directory).resolve()/mode,True,mode)
    finally:
        os.chdir(src)
