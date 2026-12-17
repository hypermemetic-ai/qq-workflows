"""Two registered profiles, one installed harness. Synthetic seat and files only."""
import hashlib
import json
from pathlib import Path
import re
import runpy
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
        for marker in ('FOREIGN-PROJECT', 'ADVISOR-ONLY', 'PROJECT-OVERRIDE', 'Workflows on Pi'):
            assert marker not in packet, marker
        assert 'CORRECTED-PICK: use the second instead.' in packet and 'OPEN-QUESTION' in packet
        assert 'TOOL-QUOTE: use the rejected sample.' in packet
        if worker:
            assert not {'execute','git','skill','work_history','report_issue','message',self.read}.intersection(names)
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
                return call('bash', command='node ~/.t3/workflow-support/cgx/compare.mjs')
            assert n == 4 and 'GUARDED-COMPARISON' in out, (n,out[:150])
            return 'Second sample checked.'

        assert names == ['execute','git','manage_execution',self.read,'skill'], names
        assert 'RESULTS-LEAD' in packet and 'DESIGN-LEAD' in packet
        assert 'openspec-explore' in packet and 'owner-approval' in packet
        if n <= 6:
            action = self.recover(n, last, out, call)
            if action:
                return action
        n -= 5
        if n == 1:
            actions = next(t for t in tools if t['name']=='git')['parameters']['properties']['action']
            assert actions['enum'] == ['status','cached']
            return call('skill', name='owner-approval')
        if n == 2:
            assert 'SKILL-BODY' in out, out[:150]
            return call('git', action='cached')
        if n == 3:
            assert 'On branch main' in out and 'AGENTS.md' in out, out[:160]
            return call('git', action='commit')
        if n == 4:
            assert 'validation' in out.lower() or 'enum' in out.lower(), out[:180]
            return call('manage_execution', request=self.foreign.parent.name, action='accept', instruction='Wrong grant')
        if n == 5:
            assert 'superseded' in out, out[:180]
            return 'Ready.'
        if n == 6:
            return call('execute', task=self.task)
        if n == 7:
            self.request = re.search(r'Started ([a-f0-9-]{36})', out)[1]
            return 'Started.'
        if n == 8:
            return call('manage_execution', request=self.request, action='steer', instruction='Check the second sample.')
        if n == 9:
            assert 'Correction queued' in out, out[:180]
            return 'Corrected.'
        if n == 10:
            assert f'Checked execution {self.request}' in packet and 'Second sample checked.' in packet
            self.receipt = self.storage/'requests'/self.request/'result-1'
            self.good = self.receipt.read_bytes()
            self.receipt.write_bytes(self.foreign.read_bytes())
        if n == 11:
            self.receipt.write_bytes(self.good)
            assert 'superseded' in out, out[:180]
        if n in (10, 11):
            return call('manage_execution', request=self.request, action='accept', instruction='Checked sample and correction.')
        if n == 12:
            assert 'Accepted.' in out, out[:180]
            return 'Reviewed.'
        if n == 13:
            assert 'Reviewed.' in packet and 'Continue the same design' in packet
            return call('skill', name='../../.t3/workflow-support/registry.json')
        if n == 14:
            assert 'Unknown skill.' in out, out[:150]
            self.resumed = True
            return 'Continued.'
        assert 'ROLLBACK-CHECK' in packet and 'SECOND-RESUME' in packet and 'delta_since_target_last_seen' in packet
        if n == 15:
            return call(self.read, itemId=self.item, textOffset=4000)
        assert n == 16 and json.loads(out)['items'][0]['text'] == self.original[4000:]
        return 'Resumed.'

    def test(self, h, settings, workflows_thread, workflows_session, errors):
        self.active, self.steered = threading.Event(), threading.Event()
        self.foreign, = (h.base/'requests').glob('*/result-0')
        self.foreign_thread = workflows_thread
        repo = h.home/'projects/cgx'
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
        pid = re.search(r'Added project ([a-f0-9-]+)', h.run(h.binary,'project','add',repo))[1]
        self.tid = tid = str(uuid.uuid4())
        self.storage = h.base/'projects'/hashlib.sha256(pid.encode()).hexdigest()
        support = h.home/'.t3/workflow-support'
        (support/'cgx').mkdir(parents=True)
        (support/'cgx/compare.mjs').write_text('console.log("GUARDED-COMPARISON")')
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
                        architectProfile=dict(projectAdvisors=dict(scratchProject='excluded',passages=[sources[0]])))
        # Binding only. Don't invoke the advisor, writer, lifecycle or reporting path.
        scripts = h.src.parents[2]/'skills/t3-openspec-architect/scripts'
        reporter = runpy.run_path(str(scripts/'astra_reply.py'))['CaseReporter']
        def draft():
            return reporter.for_parent(h.data.parent,tid)
        (support/'registry.json').write_text(json.dumps(registry))
        env = dict(QQ_PI_PROJECT_NAME='cgx', QQ_PI_PROJECT_ID=pid, QQ_PI_EFFORT=h.effort, QQ_PI_WORKSPACE='1')
        launch = h.src.parent/'pi-architect'
        settings['providerInstances']['piProject-cgx'] = dict(driver='pi',displayName='Synthetic Project',enabled=True,
            config=dict(binaryPath=str(launch),launchArgs=''),
            environment=[dict(name=k,value=v,sensitive=False) for k,v in env.items()])
        (h.data/'settings.json').write_text(json.dumps(settings))
        h.restart(drained=True)
        def send(*args):
            h.run(h.node,h.src/'send.mjs',h.binary,str(h.port),tid,*args)
        def complete(total):
            h.wait(lambda: errors or h.states(tid)==['completed']*total or 'failed' in h.states(tid),22)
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
        assert draft().draft_checks == ['WORDS-SHARED','ADVISOR-ONLY']
        send('--project-switch','piProject-cgx',h.effort)
        turn('AGREED-DECISION',4)
        original = Path(native())
        assert original.parent == self.storage/'sessions'/hashlib.sha256(tid.encode()).hexdigest()
        assert draft() is None and not (h.home/'wrong-sessions').exists()
        h.restart(drained=True)
        turn('Apply the decision.',5)
        assert Path(native()) == original
        assert self.active.wait(8)
        turn('Change the sample.',6)
        self.steered.set()
        complete(7)  # automatic delivery after the correction turn ended
        assert not (repo/'stale').exists() and not (h.home/'commit-attempt').exists()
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
        assert draft().draft_checks == ['WORDS-SHARED','ADVISOR-ONLY']
        turns = [r for r in map(json.loads, source.read_text().splitlines()) if r[0]=='turn/start']
        assert len(turns) == 4 and all(r[1:3] == ['gpt-6.3-astra',h.effort] for r in turns)
        delta = source.read_bytes()[len(saved):]
        assert b'ROLLBACK-CHECK' in delta and b'Continued.' in delta and b'delta_since_target_last_seen' in delta
        assert not any(tag in delta for tag in (b'ORIGINAL-PICK', b'END-OF-SOURCE', b'SKILL-BODY', b'RESULTS-LEAD'))
        send('--project-switch','piProject-cgx',h.effort)
        turn('SECOND-RESUME',10)
        assert Path(native()) == original and original.read_bytes().startswith(saved_pi) and draft() is None
        print('PASS: same thread Codex → Pi → Codex → Pi, native IDs + journal prefixes, draft binding only on Codex')
        print('PASS: CGX-shaped profile, rules + skills, status only, inherited correction, signed return and resume')

        # Reject foreign journals in both directions before starting Pi.
        bridge = str(h.home/'.t3/caches/pi-t3-mcp-extension.ts')
        def denied(cwd, opts, journal, reason):
            result = subprocess.run([launch,'--mode','rpc',*(['--session',journal] if journal else []),'--extension',bridge],
                cwd=cwd, env={**h.env,**opts,'T3_PI_MCP_EXTENSION_PATH':bridge,'T3_PI_RUNTIME_MODE':'full-access'},
                stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=5)
            assert result.returncode and reason in result.stderr, result.stderr[:180]
        env['T3CODE_THREAD_ID'] = tid
        denied(repo,env,workflows_session,'wrong session')
        denied(h.work,dict(QQ_PI_PROJECT_ID=(h.home/'id').read_text()),original,'wrong session')
        denied(h.work,env,None,'wrong checkout')
        denied(repo,{**env,'QQ_PI_PROJECT_ID':(h.home/'id').read_text()},None,'permission mismatch')
        denied(repo,{**env,'QQ_PI_WORKSPACE':'0'},None,'unsupported project role')
        other = 'xhigh' if h.effort == 'high' else 'high'
        denied(repo,{**env,'QQ_PI_EFFORT':other},original,'project effort mismatch')
        foreign_copy = original.with_name('foreign.jsonl')
        shutil.copy(workflows_session, foreign_copy)
        denied(repo,env,foreign_copy,'wrong session root')
        (support/'registry.json').write_text(json.dumps({**registry, 'environmentId':'foreign'}))
        denied(repo,env,original,'project guidance unavailable')
        registry['architectProfile']['excludedProjects'] = [pid]
        (support/'registry.json').write_text(json.dumps(registry))
        denied(repo,env,original,'enrolled project architect')
        registry['architectProfile'].clear()
        registry['seats'].clear()
        (support/'registry.json').write_text(json.dumps(registry))
        denied(repo,env,original,'enrolled project architect')
        print('PASS: wrong project, checkout, effort, role, environment, seat, session, grant and signed receipt refused')
