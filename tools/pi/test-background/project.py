"""Two registered profiles, one installed harness. Synthetic seat and files only."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import uuid


class Probe:
    read = 'mcp__t3-code__t3_thread_read'
    original = 'ORIGINAL-PICK: first. Evidence: docs/research/pressure.md. ' + 'example '*600 + 'END-OF-SOURCE'

    def recover(self, n, last, out, call):
        if n == 1:
            handoff = last['content'][0]['text']
            assert last['role'] == 'user' and handoff.endswith('User message:\nAGREED-DECISION')
            assert 'older omitted items are not listed' in handoff and 'ORIGINAL-PICK' not in handoff
            assert re.search(r'\[Historical user; user_message; [^\n]+\]\nCORRECTED-PICK: use the second instead. OPEN-QUESTION:', handoff)
            assert re.search(r'\[Historical assistant; command_execution; [^\n]+\]\nCommand: [^\n]+\nExit code: 0\nTOOL-QUOTE:', handoff)
            self.handoff = handoff
            return call(self.read, threadId=self.foreign_thread, afterPosition=-1)
        if n == 2:
            assert 'Only this conversation' in out, out[:150]
            return call(self.read, afterPosition=-1)
        if n in (3,4):
            page = json.loads(out)
            assert page['hasMore'] and len(page['items']) <= 8
            if n == 3:
                assert 'ORIGINAL-PICK' not in out
                self.cursor = page['nextPosition']
                return call(self.read, afterPosition=self.cursor)
            row, = [r for r in page['items'] if r['text'].startswith('ORIGINAL-PICK')]
            assert row['position'] > self.cursor and len(row['text']) <= 160
            assert row['createdBy'] == 'user' and row['type'] == 'user_message'
            self.item = row['itemId']
            assert self.item not in self.handoff
            return call(self.read, threadId=self.tid, view='activity', itemId=self.item, maxCharsPerItem=4000)
        row, = json.loads(out)['items']
        assert row['itemId'] == self.item
        if n == 5:
            assert row['nextTextOffset'] == 4000 and row['text'] == self.original[:4000]
            self.path = re.search(r'Evidence: (\S+\.md)\.', row['text'])[1]
            return call(self.read, itemId=self.item, textOffset=row['nextTextOffset'])
        assert n == 6 and row['text'] == self.original[4000:] and row['nextTextOffset'] is None
        self.task = f'Check the corrected second sample in {self.path}. Leave timing open.'
        print('PASS:', re.search('Selected .*?omitted [0-9]+ items',self.handoff)[0],
              '· recovered unlisted original + evidence via activity and exact ID in two slices')

    def answer(self, req, tools, worker, n, call):
        # These are actual serialized requests, including incremental declarations.
        packet = json.dumps(req)
        last = req['input'][-1]
        out = str(last.get('output', ''))
        names = sorted(t['name'] for t in tools)
        for marker in ('Test standing instructions', 'PROJECT-RULE', 'COMPARE-SHARED', 'WORDS-SHARED',
                       'AGREED-DECISION', 'compare.mjs'):
            assert marker in packet, marker
        for marker in ('LARGE-DATA-', 'FOREIGN-PROJECT', 'ADVISOR-ONLY', 'PROJECT-OVERRIDE',
                       'Workflows controls', '# Pi lead', 'Project architect on Pi'):
            assert marker not in packet, marker
        for marker in ('# Pi controls', '## Project controls'):
            assert packet.count(marker) == (0 if worker else 1), marker
        assert 'CORRECTED-PICK: use the second instead.' in packet and 'OPEN-QUESTION' in packet
        assert 'TOOL-QUOTE: use the rejected sample.' in packet
        if worker:
            assert not {'execute','git','review','skill','work_history','report_issue','message',self.read}.intersection(names)
            assert 'Say play from hand' not in packet and 'Private proposal' not in packet
            assert 'ORIGINAL-PICK' not in packet and 'END-OF-SOURCE' not in packet
            assert 'RESULTS-LEAD' not in packet and 'DESIGN-LEAD' not in packet and 'SKILL-BODY' not in packet
            if n == 1:
                assert last['content'][0]['text'] == '[Architect] Assignment: ' + self.task
                self.active.set()
                assert self.steered.wait(12)
                return call('write', path='stale', content='wrong')
            if n == 2:
                assert last['content'][0]['text'] == '[Architect] Correction 1: Check the second sample.'
                return call('read', path=self.path)
            if n == 3:
                assert 'SECOND-SAMPLE' in out, out[:150]
                return call('read', path=str(self.brief))
            if n == 4:
                assert '3SEN Models character brief' in out, out[:150]
                return call('write', path='face.txt', content=self.face)
            if n == 5:
                return call('bash', command='node ~/.t3/workflow-support/cgx/compare.mjs && '
                            'git add -- face.txt data.txt && git diff --cached --check')
            assert n == 6 and 'GUARDED-COMPARISON' in out, (n,out[:150])
            return 'Second sample checked.'

        # T3 publishes the native journal before the first prompt, not at extension load.
        assert names == ['execute','git','manage_execution',self.read,'message','skill'], names
        assert 'RESULTS-LEAD' in packet and 'DESIGN-LEAD' in packet
        assert 'openspec-explore' not in packet and 'owner-approval' in packet
        if n <= 6:
            action = self.recover(n, last, out, call)
            if action:
                return action
        self.call, self.packet = call, packet
        if n == 6:
            fields = next(t for t in tools if t['name']=='git')['parameters']['properties']
            assert fields['action']['enum'] == ['status','cached'] and set(fields) == {'action'}
            self.steps = self.lead()
            return next(self.steps)
        return self.steps.send(out)

    def lead(self):
        out = yield self.call('skill', name='owner-approval')
        assert 'SKILL-BODY' in out, out[:150]
        out = yield self.call('skill', name='character-modeling-architect')
        assert 'references/handbook/README.md' in out, out[:150]
        self.brief = Path(out.splitlines()[0]).parent/'references/handbook/README.md'
        out = yield self.call('git', action='cached')
        assert 'On branch main' in out and 'AGENTS.md' in out, out[:160]
        out = yield self.call('git', action='commit')
        assert 'validation' in out.lower() or 'enum' in out.lower(), out[:180]
        out = yield self.call('manage_execution', request=self.foreign.parent.name, action='accept', instruction='Wrong grant')
        assert 'superseded' in out, out[:180]
        self.face = 'You may play from hand.\nPrompt: Play now or pass?\n'
        self.task += ' Apply this corrected face and prompt: '+self.face.strip().replace('\n',' ')
        assert self.git('rev-parse','HEAD') == self.start
        yield 'Ready.'
        out = yield self.call('execute', task=self.task)
        self.request = re.search(r'Started ([a-f0-9-]{36})', out)[1]
        yield 'Started.'
        out = yield self.call('manage_execution', request=self.request, action='steer', instruction='Check the second sample.')
        assert 'Correction queued' in out, out[:180]
        yield 'Corrected.'
        assert f'Checked execution {self.request}' in self.packet and 'Second sample checked.' in self.packet
        out = yield self.call('git',action='commit',subject='Too early',paths=['face.txt'])
        assert ('validation' in out.lower() or 'enum' in out.lower()) if self.status_only else 'outstanding work' in out, out[:180]
        self.receipt = self.storage/'requests'/self.request/'result-1'
        good = self.receipt.read_bytes()
        self.receipt.write_bytes(self.foreign.read_bytes())
        def accept():
            return self.call('manage_execution', request=self.request, action='accept', instruction='Checked sample and correction.')
        out = yield accept()
        self.receipt.write_bytes(good)
        assert 'No verified receipt. Reconcile before continuing.' in out, out[:180]
        out = yield accept()
        assert 'Accepted.' in out, out[:180]
        if not self.status_only:
            yield from self.deliver()
        yield 'Reviewed.'
        assert 'Reviewed.' in self.packet and 'Continue the same design' in self.packet
        if not self.status_only:
            out = yield self.call('git', action='push', commit=self.head)
            assert 'No current reviewed execution' in out, out[:180]
        out = yield self.call('skill', name='../../.t3/workflow-support/registry.json')
        assert 'Unknown skill.' in out, out[:150]
        self.resumed = True
        yield 'Continued.'
        assert 'ROLLBACK-CHECK' in self.packet and 'SECOND-RESUME' in self.packet and 'delta_since_target_last_seen' in self.packet
        out = yield self.call(self.read, itemId=self.item, textOffset=4000)
        assert json.loads(out)['items'][0]['text'] == self.original[4000:]
        yield 'Resumed.'

    def deliver(self):
        def stage(text):
            (self.repo/'face.txt').write_text(text)
            self.git('add','--','face.txt')
        def commit(paths=('face.txt','data.txt')):
            return self.call('git',action='commit',paths=paths,subject='Clarify the optional play')
        def push():
            return self.call('git',action='push',commit=self.head)
        out = yield commit(['face.txt'])
        assert 'exactly the accepted paths' in out, out[:180]
        self.authorize(False)
        out = yield commit()
        assert 'not authorized' in out, out[:180]
        self.authorize(True)
        stage('Changed after review.\n')
        out = yield commit()
        assert 'Accepted staged work changed' in out, out[:180]
        stage(self.face)
        (self.repo/'outside.txt').write_text('outside scope')
        self.git('add','outside.txt')
        out = yield commit(['face.txt','data.txt','outside.txt'])
        assert 'Accepted staged work changed' in out, out[:180]
        self.git('rm','-q','--cached','outside.txt')
        self.git('remote','set-url','--push','origin',self.repo.parent/'qq-workflows')
        out = yield commit()
        assert 'Project destination changed' in out and self.git('rev-parse','HEAD') == self.start, out[:180]
        self.git('config','--unset','remote.origin.pushurl')
        out = yield commit()
        self.head = self.git('rev-parse','HEAD').strip()
        assert self.head in out and 'Not pushed' in out and self.head != self.start.strip(), out[:180]
        out = yield self.call('git',action='push',commit=self.start.strip())
        assert 'Not the accepted local commit' in out, out[:180]
        hook = self.remote/'hooks/pre-receive'
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o700)
        out = yield push()
        assert 'Push unconfirmed' in out and self.remote_git('rev-parse','main') == self.start, out[:200]
        hook.unlink()
        out = yield commit()
        assert 'Commit already recorded' in out, out[:180]
        signed = self.receipt.parent/'commit'
        proof = signed.read_bytes()
        signed.write_bytes(proof+b' ')
        out = yield push()
        signed.write_bytes(proof)
        assert 'superseded' in out, out[:180]
        self.authorize(False)
        out = yield push()
        assert 'not authorized' in out, out[:180]
        self.authorize(True, 'foreign')
        out = yield push()
        assert 'Wrong project lead' in out, out[:180]
        self.authorize(True)
        self.git('remote','set-url','--push','origin',self.repo.parent/'qq-workflows')
        out = yield push()
        assert 'Project destination changed' in out, out[:180]
        self.git('config','--unset','remote.origin.pushurl')
        stage('Late change.\n')
        out = yield push()
        assert 'Accepted staged work changed' in out, out[:180]
        stage(self.face)
        # Simulate independent movement on this disposable remote only.
        other = self.remote_git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                                'commit-tree','main^{tree}','-p','main','-m','Other change').strip()
        self.remote_git('update-ref','refs/heads/main',other)
        out = yield push()
        assert 'Remote main moved' in out and self.remote_git('rev-parse','main').strip() == other, out[:180]
        self.remote_git('update-ref','refs/heads/main',self.start.strip(),other)
        assert self.pushes.read_text().splitlines() == ['push']
        if self.drop:
            (self.pushes.parent/'drop-response').touch()
        out = yield push()
        assert ('Push unconfirmed' if self.drop else 'verified on origin/main') in out, out[:180]
        assert self.remote_git('rev-parse','main').strip() == self.head
        out = yield push()
        assert 'already on origin/main' in out and self.pushes.read_text().splitlines() == ['push','push'], out[:180]
        (self.receipt.parent/'revoked').touch()
        out = yield push()
        assert 'superseded' in out and self.git('rev-parse','HEAD').strip() == self.head, out[:180]
        print('PASS: rejected push, changed scope/main/grant,', 'lost response,' if self.drop else 'confirmed push,',
              'explicit same-commit recovery, already landed and revoked work')

    def register(self, h, pid, send, session):
        host = h.work/'tools/pi/host.mjs'
        config = h.data/'settings.json'
        original = json.loads(config.read_text())['providerInstances']
        parent = session.read_bytes()
        def process():
            pids = [int(line.split()[0]) for line in (h.home/'pids').read_text().splitlines()
                    if line.endswith(' ' + self.foreign_thread)]
            os.kill(pids[-1], 0)
            return pids
        alive = process()
        def invoke(mode, *extra, name='cgx', seat=self.tid, project=pid, level=h.effort, deny=None):
            p = subprocess.run([h.node,host,mode,'--project',name,project,seat,level,*extra],
                               env=h.env,cwd=h.work,text=True,capture_output=True,timeout=52)
            assert (p.returncode and deny in p.stderr) if deny else not p.returncode, (mode,p.stderr[-180:])
            return p.stdout
        self.host = invoke
        default = json.loads(h.run(h.node,host,'plan'))
        assert default['instanceId']=='piWorkflows' and default['instance']['enabled']
        saved = config.read_bytes()
        # No headless bearer, provider discovery or Codex credentials needed.
        cli, login = h.home/'.local/bin/t3', h.home/'.codex-astra/auth.json'
        cli.unlink()
        login.rename(login.with_suffix('.away'))
        plan = json.loads(invoke('plan'))
        login.with_suffix('.away').rename(login)
        cli.symlink_to(h.binary)
        assert plan['enrolled'] and not plan['registered'] and not plan['scoped'] and not plan['machineEnabled']
        self.pin = pin = plan['pin']
        for wrong in (dict(seat=self.foreign_thread),dict(project='wrong'),dict(name='../cgx'),dict(level='low')):
            invoke('plan',deny='mismatched',**wrong)
        invoke('install',pin,deny='Missing exclusive')
        assert saved == config.read_bytes() and not self.storage.exists()
        registry = h.home/'.t3/workflow-support/registry.json'
        previous = registry.read_bytes()
        without = json.loads(previous)
        del without['architectProfile']['piProjects']
        registry.write_text(json.dumps(without))
        assert not json.loads(invoke('plan'))['enrolled']
        invoke('install',pin,deny='status-only Pi seat')
        wrong = json.loads(previous)
        wrong['architectProfile']['piProjects'][self.tid]['mainOrigin'] = 'unexpected'
        registry.write_text(json.dumps(wrong))
        invoke('plan',deny='mismatched')
        registry.write_bytes(previous)
        # Reproduce whole-entry replacement on disposable settings: an edit
        # made after the read is lost if a client blindly patches an override.
        send('--competing',pid)
        def overrides():
            return json.loads(config.read_text())['projectSettingsOverrides'][pid]
        invoke('install',pin,deny='Conflicting project provider override')
        assert overrides()['threadTitleInstructions'] == 'Intervening edit'
        send('--reserve',pid)
        reserved = overrides()
        assert 'threadTitleInstructions' not in reserved
        print('PASS: stale override patch lost a concurrent edit on T3; production helper refused it')
        method = h.home/'.t3/workflow-support/cgx/brief.mjs'
        old = method.read_bytes()
        outside = h.home/'outside.mjs'
        outside.write_bytes(old)
        method.unlink()
        method.symlink_to(outside)
        invoke('plan',deny='mismatched')
        method.unlink()
        method.write_text('// changed after plan')
        invoke('install',pin,deny='reviewed plan pin')
        method.write_bytes(old)
        for action in ('install','install','verify'):
            assert 'Discovered piProject-cgx' in invoke(action,pin)
        current = json.loads(config.read_text())['providerInstances']
        entry = current.pop('piProject-cgx')
        assert current == original and entry['enabled'] is False and overrides()==reserved
        assert json.loads(invoke('plan'))['scoped']
        method.write_text('// different binding')
        invoke('plan',deny='Conflicting project provider.')
        method.write_bytes(old)
        invoke('remove-drained',pin,deny='no conditional')
        # Exercise the real unconditional reset once on an unused disposable instance.
        send('--unregister')
        assert json.loads(config.read_text())['providerInstances'] == original
        assert overrides()['providerInstances'] == {'pi':{'enabled':False}}
        assert json.loads(invoke('plan')) == plan
        assert 'Absent' in invoke('remove-drained',pin)
        send('--reserve',pid)
        assert 'Discovered piProject-cgx' in invoke('install',pin)
        assert alive == process() and parent == session.read_bytes()
        print('PASS: dry plan, scoped create, idempotence, discovery and isolated removal; Workflows process and journal unchanged')
        return {var['name']:var['value'] for var in entry['environment']}

    def test(self, h, settings, workflows_thread, workflows_session, errors):
        self.status_only = h.sys.argv[1:] == ['--project-host']
        self.active, self.steered = threading.Event(), threading.Event()
        self.foreign, = (h.base/'requests').glob('*/result-0')
        self.foreign_thread = workflows_thread
        self.repo = repo = h.home/'projects/cgx'
        for folder in ('docs/research','tools/measure','openspec/changes','.pi/skills/untrusted'):
            (repo/folder).mkdir(parents=True)
        h.run('git','-C',repo,'init','-q','-b','main')
        # --no-approve by itself does not disable Pi context file discovery.
        (repo/'AGENTS.md').write_text('PROJECT-OVERRIDE\nPROJECT-RULE\nPROJECT-OVERRIDE')
        (repo/'AGENTS.override.md').write_text('PROJECT-OVERRIDE')
        (repo.parent/'CLAUDE.md').write_text('PROJECT-OVERRIDE')
        (repo/'.pi/settings.json').write_text(json.dumps({'sessionDir':str(h.home/'wrong-sessions')}))
        (repo/'.pi/APPEND_SYSTEM.md').write_text('PROJECT-OVERRIDE')
        (repo/'.pi/skills/untrusted/SKILL.md').write_text('---\nname: untrusted\ndescription: PROJECT-OVERRIDE\n---\n')
        (repo/'docs/research/pressure.md').write_text('SECOND-SAMPLE')
        (h.work/'AGENTS.md').write_text('FOREIGN-PROJECT')
        (h.work/'scripts').mkdir()
        shutil.copy(h.src.parents[2]/'scripts/git-status.mjs', h.work/'scripts')
        skill = h.home/'.codex/skills/owner-approval'
        skill.mkdir(parents=True)
        (skill/'SKILL.md').write_text('---\nname: owner-approval\ndescription: Synthetic approval rule\n---\nSKILL-BODY')
        self.git = lambda *args: h.run('git','-C',repo,*args)
        remote = self.remote = h.home/'upstream.git'
        self.remote_git = lambda *args: h.run('git','-C',remote,*args)
        h.run('git','init','-q','--bare','-b','main',remote)
        self.git('config','user.name','Fixture')
        self.git('config','user.email','fixture@example.invalid')
        self.git('add','docs')
        self.git('commit','-qm','Baseline')
        self.start = self.git('rev-parse','HEAD')
        self.git('remote','add','origin',remote)
        self.git('push','-qu','origin','main')
        self.pushes = h.home/'pushes'
        self.drop = h.effort == 'xhigh'
        h.script(h.home/'bin/git', """
if [ "$1" = push ]; then
  [ "$#" = 6 ] && [ "$2" = --porcelain ] && [ "$3" = --no-follow-tags ] && [ "$4" = --recurse-submodules=no ] && [ "$5" = origin ] || exit 10
  echo push >>"$HOME/pushes"
  /usr/bin/git "$@"
  [ ! -e "$HOME/drop-response" ] || exit 128
  exit 0
fi
exec /usr/bin/git "$@"
""")
        pid = re.search(r'Added project ([a-f0-9-]+)', h.run(h.binary,'project','add',repo))[1]
        self.tid = tid = str(uuid.uuid4())
        self.storage = h.base/'projects'/hashlib.sha256(pid.encode()).hexdigest()
        support = h.home/'.t3/workflow-support'
        (support/'cgx').mkdir(parents=True)
        (support/'cgx/compare.mjs').write_text('import {writeFileSync} from "node:fs"; '
            'writeFileSync("data.txt", "LARGE-DATA-0123456789abcdef\\n".repeat(10000)); console.log("GUARDED-COMPARISON")')
        (support/'cgx/brief.mjs').write_text('// Fixture brief')
        sources = []
        for marker in ('RESULTS-LEAD','DESIGN-LEAD','COMPARE-SHARED','WORDS-SHARED','ADVISOR-ONLY'):
            file = support/(marker+'.md')
            file.write_text('Before\n'+marker+'\nAfter')
            methods = [file]
            if marker == 'DESIGN-LEAD':
                methods.append(repo/'docs/research/pressure.md')
            if marker == 'COMPARE-SHARED':
                methods.extend([support/'cgx/compare.mjs',support/'cgx/brief.mjs'])
            sources.append(dict(scope=marker,path=str(file),start=marker,end=marker,seatOnly=marker.endswith('LEAD'),
                                methods=list(map(str, methods)),
                                draftCheck='advisorOnly' if marker=='ADVISOR-ONLY' else marker=='WORDS-SHARED'))
        # Only this passage is registered, not the whole file or its siblings.
        sources.append(dict(scope='local',path=str(repo/'AGENTS.md'),start='PROJECT-RULE',end='PROJECT-RULE'))
        registry = dict(environmentId=(h.data/'environment-id').read_text().strip(), seats={tid:sources},
                        inbox=dict(threadId=self.foreign_thread),
                        architectProfile=dict(scratchProject='excluded', piProjects={tid:dict(name='cgx',projectId=pid)}))
        (h.work/'tools').mkdir(exist_ok=True)
        # Exercise canonical-path validation without a test exemption in the launcher.
        (h.home/'.local/bin/t3').symlink_to(h.binary)
        for folder in ('tools/pi','skills/t3-openspec-architect/scripts','skills/character-modeling-architect'):
            shutil.copytree(h.src.parents[2]/folder, h.work/folder, ignore=shutil.ignore_patterns('__pycache__'))
        def authorize(value, project=pid):
            registry['architectProfile']['piProjects'][tid].update(directMain=value, projectId=project,
                mainOrigin=str(remote) if value else None)
            (support/'registry.json').write_text(json.dumps(registry))
        self.authorize = authorize
        authorize(False)
        (support/'registry.json').chmod(0o600)
        launch = h.work/'tools/pi/pi-architect'
        def send(*args):
            h.run(h.node,h.src/'send.mjs',h.binary,str(h.port),tid,*args)
        def complete(total):
            h.wait(lambda: errors or h.states(tid)==['completed']*total or 'failed' in h.states(tid),45)
            assert not errors and h.states(tid)==['completed']*total, (errors,h.states(tid))
        def turn(message,total):
            send(message)
            complete(total)
        def native():
            return h.db.execute("SELECT json_extract(p.payload_json,'$.nativeThreadRef.nativeId') "
                'FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p '
                'ON p.provider_thread_id=t.active_provider_thread_id WHERE t.thread_id=?',(tid,)).fetchone()[0]
        send('--project-fixture',pid,h.effort)
        turn('Compare the two samples.',1)
        codex = native()
        turn(self.original,2)
        turn('CORRECTED-PICK: use the second instead. OPEN-QUESTION: compare timing?',3)
        source = h.home/('original-' + codex)
        saved = source.read_bytes()
        env = self.register(h, pid, send, Path(workflows_session))
        assert native() == codex and source.read_bytes() == saved
        send('--project-switch','piProject-cgx',h.effort)
        turn('AGREED-DECISION',4)
        original = Path(native())
        assert original.parent == self.storage/'sessions'/hashlib.sha256(tid.encode()).hexdigest()
        assert not (h.home/'wrong-sessions').exists()
        if not self.status_only:
            authorize(True)
        h.restart(drained=True)
        turn('Apply the decision.',5)
        assert Path(native()) == original
        assert self.active.wait(8)
        turn('Change the sample.',6)
        self.steered.set()
        complete(7)  # automatic delivery after the correction turn ended
        assert not (repo/'stale').exists() and not (h.home/'commit-attempt').exists()
        head = self.git('rev-parse','HEAD')
        if self.status_only:
            assert head == self.start and not self.pushes.exists()
            assert self.face == (repo/'face.txt').read_text()
            self.host('remove-drained',self.pin,deny='still references')
            print('PASS: status-only Git after scoped enrollment; no active removal')
        else:
            assert head == h.run('git','-C',remote,'rev-parse','main') and self.git('rev-parse','HEAD^') == self.start
            assert self.git('diff','--name-only','HEAD^','HEAD') == 'data.txt\nface.txt\n'
            assert self.git('show','HEAD:face.txt') == self.face and not self.git('log','-1','--format=%B').count('Workflow-Record')
            patch_size = len(self.git('diff','HEAD^','HEAD').encode())
            assert patch_size >= 274754 and (repo/'outside.txt').read_text() == 'outside scope'
            print('PASS: one checked commit,',
                  patch_size, 'patch bytes kept out of inference')
        assert not (h.base/'requests'/self.request).exists()
        assert 'RESULTS-LEAD' not in (self.receipt.parent/'snapshot').read_text()
        assert 'SKILL-BODY' not in (self.receipt.parent/'snapshot').read_text()
        assert json.loads((self.storage/'routed/auth.json').read_text()) == {}
        h.restart(drained=True)
        turn('Continue the same design.',8)
        assert Path(native()) == original and self.resumed
        saved_pi = original.read_bytes()
        assert source.read_bytes() == saved
        send('--project-switch','codex',h.effort)
        turn('ROLLBACK-CHECK',9)
        assert native() == codex and source.read_bytes().startswith(saved)
        turns = [r for r in map(json.loads, source.read_text().splitlines()) if r[0]=='turn/start']
        assert len(turns) == 4 and all(r[1:3] == ['gpt-6.3-astra',h.effort] for r in turns)
        delta = source.read_bytes()[len(saved):]
        assert b'ROLLBACK-CHECK' in delta and b'Continued.' in delta and b'delta_since_target_last_seen' in delta
        assert not any(tag in delta for tag in (b'ORIGINAL-PICK', b'END-OF-SOURCE', b'SKILL-BODY', b'RESULTS-LEAD'))
        send('--project-switch','piProject-cgx',h.effort)
        turn('SECOND-RESUME',10)
        assert Path(native()) == original and original.read_bytes().startswith(saved_pi)
        print('PASS: same thread Codex → Pi → Codex → Pi, native IDs + journal prefixes')
        print('PASS: CGX-shaped profile, rules + skills, inherited correction, signed return and resume')

        foreign = h.home/'linked'
        self.git('worktree','add','-q','--detach',foreign)
        env['T3CODE_THREAD_ID'] = tid
        def rejected(reason, cwd=repo, **changes):
            runenv = dict(**h.env, **env, T3_PI_RUNTIME_MODE='full-access', QQ_PI_REVIEW='1',
                          QQ_PI_SESSION_FILE=str(original))
            proc = subprocess.run(['python3','-IB',h.src.parent/'project-control.py'],
                cwd=cwd, env={**runenv,**changes}, input='{"action":"commit"}',
                capture_output=True, text=True, timeout=5)
            assert proc.returncode and reason in proc.stderr, proc.stderr[-200:]
        rejected('Wrong project lead', foreign)
        rejected('Wrong project lead', QQ_PI_REQUEST=self.request)
        rejected('Wrong project lead', QQ_PI_PROJECT_ID=(h.home/'id').read_text())
        rejected('No registered project lead', QQ_PI_SESSION_FILE=str(workflows_session))
        rejected('Project run stopped or replaced')
        assert self.git('rev-parse','HEAD') == head
        print('PASS: linked checkout, worker, project, native ID and inactive run rejected')

        # Reject foreign journals in both directions before starting Pi.
        bridge = str(h.home/'.t3/caches/pi-t3-mcp-extension.ts')
        def denied(cwd, opts, journal, reason):
            result = subprocess.run([launch,'--mode','rpc',*(['--session',journal] if journal else []),'--extension',bridge],
                cwd=cwd, env={**h.env,**opts,'T3_PI_MCP_EXTENSION_PATH':bridge,'T3_PI_RUNTIME_MODE':'full-access'},
                stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=5)
            assert result.returncode and reason in result.stderr, result.stderr[:180]
        denied(foreign,env,None,'wrong checkout')
        denied(repo,env,workflows_session,'wrong session')
        denied(h.work,dict(QQ_PI_PROJECT_ID=(h.home/'id').read_text()),original,'wrong session')
        denied(h.work,env,None,'wrong checkout')
        denied(repo,{**env,'QQ_PI_PROJECT_ID':(h.home/'id').read_text()},None,'permission mismatch')
        denied(repo,{**env,'QQ_PI_WORKSPACE':'0'},None,'unsupported project role')
        denied(repo,{**env,'QQ_PI_PROJECT_PIN':'f'*64},None,'seat or instructions changed')
        other = 'xhigh' if h.effort == 'high' else 'high'
        denied(repo,{**env,'QQ_PI_EFFORT':other},original,'project effort mismatch')
        foreign_copy = original.with_name('foreign.jsonl')
        shutil.copy(workflows_session, foreign_copy)
        denied(repo,env,foreign_copy,'wrong session root')
        seat = registry['architectProfile'].pop('piProjects')
        (support/'registry.json').write_text(json.dumps(registry))
        denied(repo,env,original,'wrong Pi seat registration')
        registry['architectProfile']['piProjects'] = seat
        (support/'registry.json').write_text(json.dumps({**registry, 'environmentId':'foreign'}))
        denied(repo,env,original,'project guidance unavailable')
        registry['architectProfile']['excludedProjects'] = [pid]
        (support/'registry.json').write_text(json.dumps(registry))
        denied(repo,env,original,'enrolled project architect')
        registry['architectProfile'].clear()
        registry['seats'].clear()
        (support/'registry.json').write_text(json.dumps(registry))
        denied(repo,env,original,'enrolled project architect')
        print('PASS: wrong project, checkout, effort, role, environment, seat, session and registration pin refused')
