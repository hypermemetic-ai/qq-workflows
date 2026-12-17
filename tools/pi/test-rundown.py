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

    def job(self, n, owner, status='completed', revoke=False, project=rd.PROJECT, title='PRIVATE TITLE', **refs):
        key = str(uuid4())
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
        grant = dict(thread='old',parent='native',parentFile='old-file',request=key,owner=f'{owner:08x}',
            taskId=task,childThreadId=key,callEntry=key,status='dispatched',prompt='PRIVATE ASSIGNMENT', **refs)
        if title:
            grant['presentation'] = dict(title=title, snapshotHash='a'*64)
        sign('grant',grant)
        if revoke:
            write('revoked',b'')
        sign('result-0',dict(receipt=dict(grant,status='returned',digest=key,worker=key,last=key,revision=0),
                             result='PRIVATE MAIL'))
        return dict(request=key,thread=key,taskId=task,childThreadId=key,inherited=[grant['owner']],
                    digest=key,call=key,revision=0,review=f'{1000+n:08x}',finished=True,last=key)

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
        self.assertIn('1 direct, 0 context only verified record',view)
        self.assertIn('0 direct, 1 context only',view)
        self.assertIn('2 unique attempts: 2 verified record',view)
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
        self.assertIn(edge,rd.report(self.db,a['request']))
        self.assertNotIn('PRIVATE',view)
        self.land(1,[a,follow])
        self.assertIn(edge,rd.report(self.db,follow['request']))
        # Same delivery, but no matching immediate parent, or conflicting evidence.
        for refs in [dict(checkpoint='bbbbbbbb'), dict(checkpoint=a['review'],afterReview='other')]:
            other = self.job(3,2,**refs)
            self.assertNotIn('after review of',rd.report(self.db,other['request']))
        self.db.execute("DELETE FROM orchestration_v2_projection_messages WHERE run_id='run3'")
        self.assertNotIn('after review of',rd.report(self.db))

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
        self.assertIn('2 unknown',view)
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
