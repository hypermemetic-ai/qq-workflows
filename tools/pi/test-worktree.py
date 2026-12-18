"""Disposable Git + T3 projections. Build arguments only, never start a provider or advisor."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import shutil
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


def test(home):
    os.umask(0o077)
    env = os.environ
    env.clear()
    env.update(HOME=str(home), TMPDIR=str(home), PATH='/usr/bin:/bin', PI_OFFLINE='1')
    os.chdir(home)
    t3 = home/'.t3'
    data, root = t3/'userdata', home/'projects/logic'
    work = home/'projects/qq-workflows'
    tools = work/'tools/pi'
    scripts = work/'skills/t3-openspec-architect/scripts'
    bridge = t3/'caches/pi-t3-mcp-extension.ts'
    skill = home/'.codex/skills/owner-approval'
    for folder in [data, t3/'workflow-support', t3/'astra-reply', root/'openspec', tools, scripts, bridge.parent,
                   home/'projects/qq-agents', skill, work/'vendor/openspec/skills/explore']:
        folder.mkdir(parents=True)
    for file in ['pi-architect','PROJECT.md','project-control.py','test-worktree.mjs', *src.glob('*.ts')]:
        shutil.copy(src/file, tools)
    for file in ('workflow_support.py','astra_reply.py','advisor_reports.py'):
        shutil.copy(src.parents[1]/'skills/t3-openspec-architect/scripts'/file, scripts)
    (tools/'node_modules').symlink_to(mods)
    (home/'projects/qq-agents/AGENTS.md').write_text('Global fixture')
    (skill/'SKILL.md').write_text('Owner approval')
    (work/'vendor/openspec/skills/explore/SKILL.md').write_text('Canonical skill')
    bridge.write_text('export default pi => pi.registerTool(globalThis.historyTool)')
    (data/'environment-id').write_text('fixture')
    (t3/'astra-reply/advisor.json').write_text(json.dumps(dict(model='gpt-6.3-astra',effort='high')))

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
    (root/'AGENTS.md').write_text('Canonical policy')
    (linked/'AGENTS.md').write_text('Untrusted policy')
    (linked/'dirty').write_text('Existing edits')
    def state():
        return git('branch','--show-current',cwd=linked), git('status','--porcelain',cwd=linked), (linked/'dirty').read_bytes()
    before = state()
    assert before[0]=='topic' and 'dirty' in before[1]

    pid, tid, codex = [str(uuid4()) for _ in range(3)]
    lead = 'piProject-logic'
    seat = dict(name='logic',projectId=pid)
    rule = dict(scope='Policy',path=str(root/'AGENTS.md'),start='Canonical',end='policy',draftCheck=True)
    profile = dict(piProjects={tid:seat},projectAdvisors=dict(scratchProject='scratch',passages=[rule]))
    registry = dict(environmentId='fixture',inbox=dict(threadId='other'),seats={tid:[rule]},architectProfile=profile)
    def save():
        (t3/'workflow-support/registry.json').write_text(json.dumps(registry))
    save()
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
    def select(provider=lead, tree=str(linked)):
        db.execute(f'DELETE FROM {table}threads WHERE thread_id=?',(tid,))
        pi = provider == lead
        key = 'new' if pi else 'old'
        model = dict(instanceId=provider,model=('openai-codex/' if pi else '')+'gpt-6.3-astra',
                     options=[dict(id='thinking' if pi else 'reasoningEffort',value='xhigh')])
        insert('threads',tid,pid,provider,'full-access',None,None,key,dict(id=tid,projectId=pid,activeProviderThreadId=key,
               modelSelection=model,worktreePath=tree))
        return db.execute(f"SELECT json_extract(payload_json,'$.nativeThreadRef.nativeId') FROM {table}provider_threads WHERE provider_thread_id=?",(key,)).fetchone()[0]
    assert select('codex') == codex
    env.update(QQ_PI_PROJECT_ID=pid,QQ_PI_PROJECT_NAME='logic',QQ_PI_WORKSPACE='1',QQ_PI_EFFORT='xhigh')
    launcher = runpy.run_path(str(tools/'pi-architect'))
    build = launcher['build']
    base = launcher['BASE']/'projects'/sha256(pid.encode()).hexdigest()
    build.__globals__['BASE'] = base  # Namespace normally set by __main__; never exec Pi.
    def plan():
        with redirect_stdout(StringIO()) as output:
            launcher['registration'](tid)
        return json.loads(output.getvalue())['pin']
    pin = plan()
    assert len(pin)==129
    def install(value):
        env['QQ_PI_PROJECT_PIN'] = value
        provider = dict(driver='pi',enabled=False,config=dict(binaryPath=str(tools/'pi-architect'),launchArgs=''),
                        environment=[dict(name=k,value=env[k]) for k in ('QQ_PI_PROJECT_ID','QQ_PI_PROJECT_NAME',
                                     'QQ_PI_WORKSPACE','QQ_PI_EFFORT','QQ_PI_PROJECT_PIN')])
        (data/'settings.json').write_text(json.dumps(dict(providerInstances={lead:provider},
            projectSettingsOverrides={pid:dict(providerInstances={lead:dict(enabled=True)})})))
    install(pin)
    env.update(T3CODE_THREAD_ID=tid,T3_PI_RUNTIME_MODE='full-access',T3_PI_MCP_EXTENSION_PATH=str(bridge),
               PI_CODING_AGENT_DIR=str(base/'routed'))
    def launch(cwd=linked, journal=None):
        os.chdir(cwd)
        for key in ['QQ_PI_REVIEW','QQ_PI_MAIN','QQ_PI_SEAT']:
            env.pop(key,None)
        args = build(['--mode','rpc',*(['--session',journal] if journal else []),'--extension',str(bridge)])
        assert 'Canonical policy' in env['QQ_PI_SEAT'] and 'Untrusted policy' not in env['QQ_PI_SEAT']
        assert '--no-context-files' in args and '--no-builtin-tools' in args
        if not env.get('QQ_PI_REQUEST'):
            assert env['QQ_PI_REVIEW']=='1' and str(work/'vendor/openspec/skills') in args
            assert str(base/'sessions'/sha256(tid.encode()).hexdigest()) in args
        return args
    select()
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
    insert('runs',tid,'run','new',lead,'running',1,dict(activeAttemptId='attempt',rootNodeId='root'))
    insert('run_attempts',tid,'run','new',lead,'running','attempt',dict(nativeThreadId=journal))
    control = runpy.run_path(str(tools/'project-control.py'))
    live = control['live']
    assert live()==(seat,['run','attempt'])
    settings = data/'settings.json'
    original = settings.read_text()
    for kind in ('removed','moved','shared'):
        cfg = json.loads(original)
        switches = cfg['projectSettingsOverrides']
        if kind != 'removed':
            switches['other'] = switches[pid]
        if kind != 'shared':
            del switches[pid]
        settings.write_text(json.dumps(cfg))
        denied(live,'Wrong project lead')
        assert not control['advisor'].CaseReporter.for_parent(t3,tid)
        settings.write_text(original)
    env['QQ_PI_PROJECT_PIN'] = canonical
    denied(live,'Wrong project lead')
    env['QQ_PI_PROJECT_PIN'] = pin
    reporter = control['advisor'].CaseReporter.for_parent(t3,tid)
    assert reporter.direct_advice and reporter.advice_only and reporter.draft_checks==['Canonical policy']
    denied(lambda:control['publish']({},live()),'Direct main delivery not authorized')
    os.chdir(sibling)
    denied(live,'Wrong project lead')
    os.chdir(linked)
    assert select('codex')==codex
    denied(live,'No registered project lead')
    assert select()==journal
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
    env['T3CODE_THREAD_ID']=tid
    launch(journal=journal)
    marker = linked/'.git'
    saved = marker.read_bytes()
    marker.unlink();marker.write_bytes(saved)
    assert plan()!=pin
    denied(live,'No registered project lead')
    sdk('stale')
    denied(launch,'seat or instructions changed')
    assert before==state()
    db.close()
    print('Synthetic Codex → Pi → Codex → Pi: original ID, resumed Pi journal, advisor binding, dirty marker and branch retained; replaced checkout refused.')


node = shutil.which('node')
with tempfile.TemporaryDirectory(dir=os.environ['QQ_JOB_TMP']) as directory:
    try:
        test(Path(directory).resolve())
    finally:
        os.chdir(src)
