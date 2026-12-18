"""Offline fixtures. python3 -IB tools/pi/test-rundown.py inside qq-job."""
import hmac
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rundown as rd
import change_record as records


class Rundown(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory(dir=os.environ['QQ_JOB_TMP'])
        self.addCleanup(area.cleanup)
        home = Path(area.name)
        self.enterContext(patch.object(rd, 'PI', home/'pi'))
        self.enterContext(patch.object(records, 'STORE', home/'records'))
        self.enterContext(patch.dict(os.environ, dict(QQ_PI_PROJECT_ID=rd.PROJECT, QQ_PI_WORKSPACE='1',
            T3_PI_RUNTIME_MODE='full-access', QQ_PI_REQUEST='', T3CODE_THREAD_ID='fresh', QQ_PI_SESSION_FILE='new')))
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript('''
        CREATE TABLE projection_projects(project_id,workspace_root,deleted_at,archived_at);
        CREATE TABLE orchestration_v2_projection_threads(thread_id,project_id,runtime_mode,provider_instance_id,
            payload_json,deleted_at,archived_at,updated_at);
        CREATE TABLE orchestration_v2_projection_provider_threads(thread_id,provider_thread_id,driver,
            provider_instance_id,owner_node_id,payload_json);
        CREATE TABLE orchestration_v2_projection_runs(thread_id,run_id,provider_thread_id,provider_instance_id,
            ordinal,status,payload_json);
        CREATE TABLE orchestration_v2_projection_run_attempts(thread_id,run_id,attempt_id,provider_thread_id,
            provider_instance_id,status,payload_json);
        CREATE TABLE orchestration_v2_projection_provider_turns(thread_id,provider_thread_id,run_attempt_id,payload_json);
        CREATE TABLE orchestration_v2_projection_messages(thread_id,run_id,message_id,role,created_at,payload_json);
        CREATE TABLE orchestration_v2_projection_subagents(thread_id,run_id,subagent_id,child_thread_id,status,
            origin,driver,provider_instance_id,parent_node_id,started_at,payload_json);
        ''')
        db.execute('INSERT INTO projection_projects VALUES (?,?,NULL,NULL)',(rd.PROJECT,str(rd.ROOT)))
        for thread in ('fresh','old'):
            self.thread(thread)
        db.execute('''INSERT INTO orchestration_v2_projection_provider_threads VALUES
            ('fresh','p','pi','piWorkflows',NULL,'{"nativeThreadRef":{"nativeId":"new","strength":"strong"}}')''')
        db.execute('''INSERT INTO orchestration_v2_projection_runs VALUES
            ('fresh','reading','p','piWorkflows',1,'running','{"activeAttemptId":"read"}')''')
        db.execute('''INSERT INTO orchestration_v2_projection_run_attempts VALUES
            ('fresh','reading','read','p','piWorkflows','running','{"nativeThreadId":"new"}')''')
        self.log = []
        self.enterContext(patch.object(rd, 'git', side_effect=self.git))

    def git(self, *args):
        if args[0] == 'rev-parse':
            return 'f'*40
        if args[0] == 'diff':
            return ''
        latest = args[1] == '--first-parent'
        return '\n'.join(row[0 if latest else 1] for row in reversed(self.log))

    def thread(self, thread, project=rd.PROJECT):
        self.db.execute('''INSERT INTO orchestration_v2_projection_threads VALUES
            (?,?,'full-access','piWorkflows',?,NULL,NULL,0)''',(thread, project,
            json.dumps(dict(worktreePath=str(Path.cwd()),activeProviderThreadId='p'))))

    def turn(self, n, creator='user', strength='strong', wake=None):
        run, msg = f'run{n}', f'message{n}'
        self.db.execute('''INSERT INTO orchestration_v2_projection_runs VALUES
            ('old',?,'old-p','piWorkflows',?,'completed',?)''', (run,n,json.dumps(dict(
                userMessageId=msg,rootNodeId='root',activeAttemptId=run))))
        self.db.execute('''INSERT INTO orchestration_v2_projection_provider_turns VALUES ('old','old-p',?,?)''',
            (run,json.dumps(dict(nativeTurnRef=dict(strength=strength,nativeId=f'{n:08x}'),
                                 nativeThreadRef=dict(strength='strong',nativeId='old-file')))))
        opener = dict(createdBy=creator,creationSource='mobile',text='PRIVATE INPUT')
        if wake:
            opener.update(createdBy='agent', creationSource='server',
                          delegatedCompletion=dict(parentRunId='run1',taskIds=[wake['taskId']]))
        self.db.execute('''INSERT INTO orchestration_v2_projection_messages VALUES
            ('old',?,?,'user','2026-12-17T18:31:06Z',?)''',(run,msg,json.dumps(opener)))

    def job(self, n, owner, status='completed', revoke=False, project=rd.PROJECT, title='PRIVATE TITLE',
            revision=0, key=None, parent='native', parent_file='old-file', raw_child=None, shared=False, affinity=None, **refs):
        key = key or str(uuid4())
        folder = rd.PI/'requests'/key
        folder.mkdir(parents=True)
        def write(name, data):
            (folder/name).write_bytes(data)
            (folder/name).chmod(0o600)
        def sign(name, value):
            raw = json.dumps(value).encode()
            tag = hmac.new(b'fixture',f'{key}:{name}:'.encode()+raw,'sha256').hexdigest().encode()
            write(name,tag+b'\n'+raw)
        write('key',b'fixture')
        self.thread(key, project)
        task = 'node%3Adelegate-task%3A' + (f'qq-exec-{key}-'+'a'*64 if title else key)
        self.db.execute('''INSERT INTO orchestration_v2_projection_subagents VALUES
            ('old',?,?,?,?,'app_owned','pi','piWorkflows','root',?,?)''',
            (f'run{n}',task,key,status,n,json.dumps(dict(createdBy='agent',title=title or 'Check outcome'))))
        self.db.execute('''INSERT INTO orchestration_v2_projection_runs VALUES
            (?,?,'sub','piWorkflows',1,?,'{}')''',(key,key,status))
        if raw_child:
            session, journal = raw_child
            sign('claim',dict(session=session,thread=key))
            if shared:
                sign('prefix',dict(v=1,session=session))
            if affinity:
                sign('affinity',{'v':1,'session':session,**affinity})
            self.db.execute('''INSERT INTO orchestration_v2_projection_provider_threads VALUES
                (?,'sub','pi','piWorkflows',NULL,?)''',(key,json.dumps(dict(
                    nativeThreadRef=dict(nativeId=journal,strength='strong')))))
        grant = dict(thread='old',parent=parent,parentFile=parent_file,request=key,owner=f'{owner:08x}',
            taskId=task,childThreadId=key,callEntry=key,status='dispatched',prompt='PRIVATE ASSIGNMENT', **refs)
        if title:
            grant['presentation'] = dict(title=title, snapshotHash='a'*64)
        sign('grant',grant)
        if revoke:
            write('revoked',b'')
        for v in range(revision+1):
            if v:
                sign(f'steer-{v}',dict(revision=v,instruction='PRIVATE CORRECTION'))
            sign(f'result-{v}',dict(receipt=dict(grant,status='returned',digest=key,worker=key,last=key,revision=v),
                                    result='PRIVATE MAIL'))
        return dict(request=key,thread=key,taskId=task,childThreadId=key,inherited=[grant['owner']],
                    digest=key,call=key,revision=revision,review=f'{1000+n:08x}',finished=True,last=key,
                    **({'continues': refs['continues']} if 'continues' in refs else {}))

    def land(self, number, work, version=2, title='PRIVATE SUBJECT'):
        tree = 'c'*40
        ref = records.archive(dict(harness='pi',version=version,description=title,tree=tree,partial=False,
            design=dict(path='old-file',thread='native',events=[dict(item='00000001',role='user',
                time='2026-12-17T18:31:07Z', text='PRIVATE CHAT')]),work=work))
        self.log.append((f'm{number}\tbase c{number}\tMerge pull request #{number} from fixture',
                         f'c{number}\t{tree}\t{title}\t{ref}'))

    def test_public_labels(self):
        self.turn(1)
        job = self.job(1,1,title='Recover qq-relay')
        self.turn(2,'agent')
        follow = self.job(2,1,title='Compare delivery paths')
        self.land(27,[job,follow],title='Restore the project inbox')
        view = rd.report(self.db)
        self.assertIn(job['request'][:12]+' · Recover qq-relay',view)
        self.assertIn(follow['request'][:12]+' · Compare delivery paths',view)
        self.assertIn('#27 c27 → m27 · 2 verified · Restore the project inbox',view)
        self.assertIn('1 direct, 1 context only',view)
        self.assertNotIn('PRIVATE',view)
        self.assertLess(len(view),800)
        # T3 display alone cannot rename the signed task; an unpinned subject cannot label a merge.
        self.db.execute("UPDATE orchestration_v2_projection_subagents SET payload_json=json_set(payload_json,'$.title','Forged title')")
        (rd.PI/'requests'/job['request']/'grant').write_bytes(b'bad')
        (rd.PI/'requests'/follow['request']/'result-0').write_bytes(b'bad')
        view = rd.report(self.db)
        self.assertNotIn('Task titles',view)
        self.assertNotIn('Restore the project inbox',view)
        self.assertNotIn('Forged title',view)

    def test_label_fallback(self):
        self.turn(1)
        old = self.job(1,1,title=None)
        self.db.execute("UPDATE orchestration_v2_projection_subagents SET payload_json=json_set(payload_json,'$.title','Legacy rename')")
        for title in ('Check outcome','PRIVATE TITLE','Report a workflow issue','Bearer password',
                      'T'*65,'Bad\nline','QQ-EXEC:abc'):
            self.job(1,1,title=title)
        self.job(1,1,title='Never show report details',inbox='private')
        self.land(42,[old],title='Bearer sensitive')
        view = rd.report(self.db)
        self.assertIn('#42 c42 → m42 · 1 verified',view)
        self.assertNotIn('Task titles',view)
        self.assertNotIn('Bearer',view)
        self.assertNotIn('PRIVATE',view)

    def test_reopen(self):
        self.turn(1)
        question = self.job(1,1)
        self.turn(2)  # side question, not a ticket or transfer
        self.turn(3,'agent')
        followup = self.job(3,2)
        self.land(1,[question])
        self.land(2,[question,followup])
        rd.authorize(self.db)
        view = rd.report(self.db)
        self.assertIn('1 direct, 0 context only merged (verified record)',view)
        self.assertIn('0 direct, 1 context only',view)
        self.assertIn('2 unique attempts: 2 merged (verified record)',view)
        self.assertIn('1 shared with #1',view)
        self.assertIn('18:31:07Z',view)
        self.assertNotIn('PRIVATE',view)
        ref = next(s.split()[0] for s in view.splitlines() if ' r1 ' in s)
        detail = rd.report(self.db,ref)
        self.assertIn('message message1',detail)
        self.assertEqual(detail.count(question['request']),1)
        self.assertNotIn(followup['request'],detail)
        self.assertIn('Fulfillment unknown',detail)
        self.assertNotIn('PRIVATE',detail)
        self.assertIn('unassigned',rd.report(self.db, followup['request']))
        (rd.PI/'requests'/question['request']/'result-0').write_bytes(b'bad')
        self.assertNotIn('verified record',rd.report(self.db,ref))

    def test_review_parent(self):
        self.turn(1)
        a = self.job(1,1)
        self.turn(2)  # side question B
        self.assertNotIn(' r2 ', rd.report(self.db))
        self.turn(3,wake=a)
        follow = self.job(3,2,checkpoint=a['review'],afterReview=a['request'])
        rd.authorize(self.db)  # fresh architect, before any commit
        edge = f"{follow['request'][:12]} r3 · after review of {a['request'][:12]} r1 · unassigned"
        view = rd.report(self.db)
        self.assertIn(edge,view)
        self.assertIn('1 direct, 0 context only',view)
        self.assertIn('0 direct, 1 context only',view)
        detail = rd.report(self.db,a['request'])
        self.assertIn(edge,detail)
        self.assertIn('reviewed',detail)
        self.assertNotIn(follow['request'],detail)
        self.assertNotIn('continues',detail)
        self.assertNotIn('PRIVATE',view)
        self.land(1,[a,follow])
        self.assertIn(edge,rd.report(self.db,follow['request']))
        # Same delivery, but no matching immediate parent, or conflicting evidence.
        for refs in [dict(checkpoint='bbbbbbbb'), dict(checkpoint=a['review'],afterReview='other')]:
            other = self.job(3,2,**refs)
            self.assertNotIn('after review of',rd.report(self.db,other['request']))
        self.db.execute("DELETE FROM orchestration_v2_projection_messages WHERE run_id='run3'")
        self.assertNotIn('after review of',rd.report(self.db))

    def test_explicit_links_only(self):
        self.turn(1)
        first = self.job(1,1,'failed',title=None)
        self.turn(2)  # Status question, not an assignment or the start of a new chain.
        self.turn(3)
        second = self.job(3,3,continues=first['request'],revision=1)
        independent = self.job(3,3)
        self.turn(4,'agent')
        last = self.job(4,3,'running',continues=second['request'])
        self.land(81,[second,independent])
        for job in (first,second,last):
            detail = rd.report(self.db,job['request'][:12])
            for member in (first,second,last):
                self.assertIn(member['request'],detail)
            self.assertIn('continues '+first['request'][:12],detail)
            self.assertIn('failed',detail)
            self.assertIn('pending',detail)
            self.assertIn('merged (verified record) · rev 1',detail)
            self.assertIn('Fulfillment unknown',detail)
            self.assertNotIn(' r2 ',detail)
            self.assertNotIn('PRIVATE',detail)
            self.assertNotIn(independent['request'],detail)
        self.assertNotIn(first['request'],rd.report(self.db,independent['request']))
        # The still valid older receipt cannot take the place of a lost correction.
        (rd.PI/'requests'/second['request']/'result-1').unlink()
        detail = rd.report(self.db,second['request'])
        self.assertIn('no receipt',detail)
        self.assertNotIn('merged (verified record)',detail)
        self.assertNotIn('returned',detail)

    def test_bounded_linked_detail(self):
        self.turn(1)
        jobs = [self.job(1,1,title='Original work')]
        for _ in range(rd.LIMIT - 1):
            jobs.append(self.job(1,1,title='a'*64,continues=jobs[-1]['request']))
        for n in range(16):
            self.land(1000+n,jobs)
        detail = rd.report(self.db,jobs[0]['request'])
        self.assertIn('Original work',detail)
        self.assertIn('Partial view',detail)
        self.assertLess(len(detail.encode('utf-16-le'))//2,16384)

    def test_untrusted_links(self):
        self.turn(1)
        first = self.job(1,1)
        self.turn(2)
        a,b,c = (str(uuid4()) for _ in range(3))
        for job in [self.job(2,2,key=a,continues=a), self.job(2,2,key=b,continues=c),
                    self.job(2,2,key=c,continues=b),self.job(2,2,continues='../private'),
                    self.job(2,2,parent='other',continues=first['request'])]:
            self.assertNotIn('continues',rd.report(self.db,job['request']))
        later = self.job(2,2,continues=first['request'])
        (rd.PI/'requests'/first['request']/'grant').write_bytes(b'bad')
        self.assertNotIn('continues',rd.report(self.db,later['request']))

    def test_archived_parent_only(self):
        self.turn(1)
        a = self.job(1,1)
        self.turn(2,wake=a)
        self.job(2,1,checkpoint=a['review'])
        self.assertNotIn('after review of',rd.report(self.db))
        self.land(1,[a])
        self.assertIn('after review of',rd.report(self.db))
        (rd.PI/'requests'/a['request']/'revoked').touch()
        self.assertNotIn('after review of',rd.report(self.db))

    def test_stop_replace_and_legacy(self):
        self.turn(1)
        first = self.job(1,1,revoke=True)  # T3 said completed
        self.turn(2)
        self.job(2,2,'interrupted')
        self.turn(3,'agent')
        retry = self.job(3,1)
        self.turn(4,strength='weak')
        missing = self.job(4,4)
        self.land(3,[first,retry,missing],version=1)
        view = rd.report(self.db)
        self.assertIn('1 revoked',view)
        self.assertIn('1 interrupted',view)
        self.assertIn('2 returned',view)
        self.assertIn('1 unassigned (missing anchor)',view)
        self.assertNotIn('verified record',view)
        self.assertIn('unassigned',rd.report(self.db,retry['request']))
        self.assertIn('revoked',rd.report(self.db,first['request']))
        self.assertNotIn('Owner source',rd.report(self.db,missing['request']))

    def test_context_is_not_an_assignment(self):
        self.turn(1)
        self.turn(2,'agent')
        context = self.job(2,1)
        self.land(1,[context])
        view = rd.report(self.db)
        self.assertIn('0 direct, 1 context only',view)
        self.assertIn('verified record',view)
        self.db.execute('DELETE FROM orchestration_v2_projection_messages')
        detail = rd.report(self.db,context['request'])
        self.assertIn('unassigned',detail)
        self.assertNotIn('Owner source',detail)
        self.assertIn('Fulfillment unknown',detail)
        self.assertIn('T3 child',detail)
        (rd.PI/'requests'/context['request']/'grant').write_bytes(b'altered')
        self.assertNotIn('verified record',rd.report(self.db))

    def test_affinity_sample(self):
        for count, native, expected in [(40,40,'positive'),(0,0,'zero'),(None,0,'unknown'),
                                        (0,40,None),(None,40,None),(False,0,None)]:
            samples = [('first',native,50)]
            with patch.object(rd,'signed',return_value=dict(v=1,session='worker',cached=count)):
                self.assertEqual(rd.affinity_sample(None,'worker',samples),expected)
                self.assertIsNone(rd.affinity_sample(None,'other',samples))
                self.assertIsNone(rd.affinity_sample(None,'worker',['failed/retry',*samples]))

    def test_first_fork(self):
        sample = dict(v=2, session='worker', cached=24000, match=True, items=113, opening=16500,
                      fixed=10000, prior=18000, total=25000)
        def observe(m, read=24000):
            detail = {}
            with patch.object(rd, 'signed', return_value=m):
                status = rd.affinity_sample(Path('ref'), 'worker', [('first',read,60000)], detail)
            return status, list(detail.values())
        status, detail = observe(sample)
        self.assertEqual(status, 'positive')
        self.assertEqual(detail, ['First fork candidate · 113 items · parent opening read 16500 · '
                                  'final prefix/settings and routing match · read 24000 tokens · '
                                  'estimates: static 10000, through prior dispatch 18000, shared 25000.'])
        for bad in [dict(total=18000), dict(fixed=True), dict(prior=9000), dict(session='other'),
                    dict(match=1), dict(cached=0), dict(opening=False), dict(items=2), dict(secret='PRIVATE')]:
            self.assertEqual(observe({**sample, **bad}), (None, []))
        for match, state in [(False, 'mismatch'), (None, 'unavailable')]:
            status, detail = observe(dict(sample, match=match, cached=None), 0)
            self.assertEqual(status, 'unknown')
            self.assertIn(f'routing {state} · read unreported', detail[0])
        self.assertEqual(observe(dict(sample, cached=0), 0)[0], 'zero')

    def test_cache_report(self):
        root = rd.PI/'agent/sessions/fixture'
        root.mkdir(parents=True)
        def journal(*events):
            key = str(uuid4())
            file = root/f'time_{key}.jsonl'
            header = dict(type='session',id=key,cwd=str(Path.cwd()))
            file.write_text(''.join(json.dumps(r)+'\n' for r in (header,*events)))
            file.chmod(0o600)
            return key,str(file)
        def response(read, stop='toolUse'):
            return dict(type='message',message=dict(role='assistant',provider='openai-codex',
                api='openai-codex-responses',model='gpt-6.3-astra',content='PRIVATE',stopReason=stop,
                usage=dict(input=9,cacheWrite=1,cacheRead=read)))
        parent, path = journal(response(40))
        first = journal(response(0),response(90),dict(type='compaction'),response(10),
                        dict(type='usage',usage=dict(cacheRead=99999)))
        failed = journal(response(0,'error'),response(99999),response(30))
        invalid = journal(response(-1),response(0))
        for n,child in enumerate((first,failed,invalid,first),1):
            self.turn(n)
            job = self.job(n,n,parent=parent,parent_file=path,raw_child=child,shared=n == 4,affinity=dict(cached=0))
        self.turn(5)
        self.db.execute('''UPDATE orchestration_v2_projection_provider_turns
            SET payload_json=json_set(payload_json,'$.nativeThreadRef.nativeId',?)''',(path,))
        self.assertNotIn('Cache ·',rd.report(self.db))  # another actor
        with patch.dict(os.environ,dict(T3CODE_THREAD_ID='old',QQ_PI_SESSION_FILE=path)):
            view = rd.report(self.db)
            self.assertIn('first: 0/1 · median read 0 · 0/10',view)
            self.assertIn('later: 2/3 · median read 30 · 120/150',view)
            self.assertIn('after cut: 1/1 · median read 10 · 10/20',view)
            self.assertIn('parent: 1/1 · median read 40 · 40/50',view)
            detail = rd.report(self.db,job['request'])
            self.assertIn('later: 1/1 · median read 90 · 90/100',detail)
            self.assertIn('Shared prefix prepared: 1. Not proof of cache reuse.',detail)
            self.assertIn('Fork affinity sent · first cached tokens: 0 positive, 1 explicit zero, 0 unreported.',detail)
            self.assertIn('No isolated first-fork measurement.',detail)
            hot = self.job(5,5,parent=parent,parent_file=path,raw_child=journal(response(14500)),shared=True,
                           affinity=dict(v=2,cached=14500,match=True,items=110,opening=None,fixed=9500,prior=10000,total=15000))
            self.assertIn('First fork candidates (open for depth estimates): ' + hot['request'][:12], rd.report(self.db))
            observed = rd.report(self.db,hot['request'])
            self.assertIn('routing match · read 14500 tokens · estimates: static 9500, through prior dispatch 10000, shared 15000.',observed)
            self.assertNotIn('No isolated first-fork',observed)
            (rd.PI/'requests'/hot['request']/'affinity').write_bytes(b'changed')
            self.assertNotIn('First fork candidate', rd.report(self.db,hot['request']))
            (rd.PI/'requests'/job['request']/'affinity').write_bytes(b'forged')
            self.assertNotIn('Fork affinity sent',rd.report(self.db,job['request']))
            (rd.PI/'requests'/job['request']/'prefix').write_bytes(b'forged')
            self.assertNotIn('Shared prefix prepared:',rd.report(self.db,job['request']))
            self.assertNotIn('failed/retry',detail)
            for marker in ('invalid 1','failed/retry 2','unavailable 1','zero may be unreported'):
                self.assertIn(marker,view)
            for marker in ('PRIVATE',path,first[0],'99999'):
                self.assertNotIn(marker,view)
            # A swapped native projection, forged claim or linked journal is not a sample.
            self.db.execute('''UPDATE orchestration_v2_projection_provider_threads
                SET payload_json=json_set(payload_json,'$.nativeThreadRef.nativeId',?) WHERE provider_thread_id='sub' ''',
                (invalid[1],))
            self.assertNotIn('first:',rd.report(self.db))
            for claim in (rd.PI/'requests').glob('*/claim'):
                claim.write_text('forged')
            self.assertIn('unavailable 5',rd.report(self.db))
            alias = root/f'alias_{first[0]}.jsonl'
            alias.symlink_to(first[1])
            with self.assertRaises(ValueError):
                rd.cache_sample(alias,first[0])

    def test_scope(self):
        self.turn(1)
        foreign = self.job(1,1,project='other')
        self.land(1,[foreign])
        self.assertIn('0 unique attempts',rd.report(self.db))
        for change in [dict(QQ_PI_REQUEST='child'),dict(QQ_PI_PROJECT_ID='other'),dict(T3CODE_THREAD_ID='old'),
                       dict(QQ_PI_SESSION_FILE='old-file'),dict(T3_PI_RUNTIME_MODE='approval-required')]:
            with patch.dict(os.environ,change), self.assertRaises(ValueError):
                rd.authorize(self.db)
        self.db.execute("UPDATE orchestration_v2_projection_subagents SET child_thread_id='fresh'")
        with self.assertRaises(ValueError):
            rd.authorize(self.db)


if __name__ == '__main__':
    unittest.main()
