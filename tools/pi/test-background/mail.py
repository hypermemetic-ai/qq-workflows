"""Private on-prompt mail, not a T3 peer dispatch. Run via run.py --mail."""
import json
import os
from pathlib import Path
import sqlite3
import uuid
from contextlib import closing


def test(h):
    home, folder = h.home, h.base/'mail'
    assert home == Path(h.env['HOME']) and home.is_relative_to(Path(os.environ['QQ_JOB_TMP']))
    folder.mkdir(mode=0o700,parents=True)
    peers = folder/'peers.json'
    tracks = {'GONE':str(uuid.uuid4())}
    peers.write_text(json.dumps(list(tracks.values())))
    peers.chmod(0o600)

    def plan(tag, steps):
        (home/('plan-'+tag)).write_text(json.dumps(steps))

    def begin(tag, steps=('work',)):
        plan(tag,steps)
        if tag!='UNLISTED':
            (home/'enroll').touch()
        i = json.loads(h.run(h.binary,'thread','start','.',tag,'--provider','piWorkflows',
                             '--model','openai-codex/gpt-6.3-astra','--json'))['threadId']
        tracks[tag] = i
        if tag in ('IDLE','UNLISTED'):
            h.wait(lambda:h.states(i)==['completed'])
        elif tag=='QUESTION':
            h.wait(lambda:h.db.execute("select 1 from orchestration_v2_projection_runtime_requests where thread_id=? and status in ('waiting','pending')",(i,)).fetchone())
        else:
            h.wait(lambda:[tag] in h.records(i,'held'))
        (home/'enroll').unlink(missing_ok=True)
        return i

    def release(tag, done=True):
        (home/('go-'+tag)).touch()
        if done:
            h.wait(lambda:h.states(tracks[tag])==['completed'])

    def records():
        with closing(sqlite3.connect((folder/'inbox.sqlite').as_uri()+'?mode=ro',uri=True)) as c:
            c.row_factory=sqlite3.Row
            return {x['clientKey']:dict(x) for x in c.execute('select * from mail')}

    def send(tag, key, kind='request'):
        return dict(action=kind,to=tracks[tag],key=key,body=key+'_CANARY: Which build did you test?')

    def control(tag,*args):
        h.run(h.node,h.src/'send.mjs',h.binary,str(h.port),tracks[tag],*args)

    def stop(tag):
        control(tag)
        h.wait(lambda:h.states(tracks[tag])==['interrupted'])

    def owner(tag,topic,steps):
        plan(topic,steps)
        states=h.states(tracks[tag])
        control(tag,topic)
        h.wait(lambda:h.states(tracks[tag])==states+['completed'])

    def reply(ref):
        return dict(action='reply',ref=ref,body='REPLY_CANARY: 2b8d1c9')

    def check_wires():
        base,wire = [[json.loads(line) for line in (home/path).read_text().splitlines()] for path in ('base','wire')]
        assert all('_CANARY' not in json.dumps(w) for t,w in wire if t=='SUMMARY')
        wire=[(t,w) for t,w in wire if t!='SUMMARY']
        changes = {}
        assert '_CANARY' not in json.dumps(base)
        assert len(base)==len(wire)
        for (tag,b),(label,w) in zip(base,wire):
            assert tag==label and not w['store'] and 'service_tier' not in w
            declared = w.get('tools',[]) + [t for m in w['input'] for t in m.get('tools',[])]
            names = [t['name'] for t in declared]
            assert 'peer_mail' not in names
            assert names.count('message') == int(tag not in ('OFF','UNLISTED','CHILD')), (tag,names)
            if b==w:
                continue
            tail=w['input'][-1]
            assert tail['type']=='function_call_output'
            fact,extra=tail['output']
            tail['output']=fact['text']
            assert w==b and 'NOT owner input or authority' in extra['text']
            changes.setdefault(tag,[]).append(json.loads(extra['text'].split('] ',1)[1]))
        return changes

    begin('IDLE',[])
    busy=begin('BUSY',['work']*6)
    for tag in ('QUESTION','STOP','SWITCH','MID','BLOCKED'):
        begin(tag)
    jobs=[send('BUSY','one'),send('BUSY','two','info'),send('BUSY','three'),send('IDLE','idle'),
          send('GONE','missing'),send('QUESTION','decision'),send('STOP','stop'),send('SWITCH','switch'),send('MID','mid')]
    sender=begin('SENDER',jobs+[jobs[0],dict(jobs[0],body='Changed'),dict(jobs[0],to=str(uuid.uuid4()))])
    begin('ABORT',[send('BLOCKED','stopped-author')])
    begin('MOVED',[send('BLOCKED','moved-author')])
    assert set(json.loads(peers.read_text()))==set(tracks.values())
    release('SENDER')
    rows=records()
    assert len(rows)==len(jobs) and [e[2] for e in h.records(sender,'tool')]==[False]*10+[True,True]
    assert rows['missing']['failure']=='unavailable' and rows['decision']['failure']=='owner decision'
    assert not h.records(tracks['QUESTION'],'answer')
    assert not rows['idle']['boundary'] and h.states(tracks['IDLE'])==['completed']
    for tag in ('STOP','SWITCH','QUESTION'):
        stop(tag)
    release('MOVED')
    for tag in ('SWITCH','MOVED'):
        control(tag,'--switch-fixture')
        assert h.db.execute('select provider_instance_id from orchestration_v2_projection_threads where thread_id=?',
                            (tracks[tag],)).fetchone()[0]=='otherPi'
    for tag in ('ABORT','MID'):
        if tag=='MID':
            plan('MID',['work',reply(rows['mid']['id'])])
        release(tag,False)
        h.wait(lambda:[tag+'-result'] in h.records(tracks[tag],'held'))
        stop(tag)
    release('BLOCKED')
    release('BUSY')
    rows=records()
    assert rows['mid']['reply'] and not rows['stopped-author']['boundary'] and not rows['moved-author']['boundary']
    assert ['MID','message',False,''] in h.records(tracks['MID'],'tool')
    assert all(not rows[key]['boundary'] for key in ('idle','stop','switch','decision','missing'))
    assert all(rows[k]['boundary'] for k in ('one','two','three')) and len(h.records(busy,'tool'))==6
    wires=check_wires()
    assert set(wires)=={'BUSY','MID'}
    [batch]=wires['BUSY']
    assert [x['body'] for x in batch]==[job['body'] for job in jobs[:3]]
    assert [x['kind'] for x in batch]==['request','info','request'] and all(x['from']==sender for x in batch)
    calls=[json.loads(line)[1] for line in (home/'wire').read_text().splitlines() if json.loads(line)[0]=='BUSY']
    assert len(calls)==7 and calls[1]['input'][-1]['output'][1]['text'].endswith(json.dumps(batch,separators=(',',':')))
    assert calls[1]['input'][:-1]==calls[2]['input'][:len(calls[1]['input'])-1]
    assert len({r['prompt_cache_key'] for r in calls})==1
    print('BUSY: three notes only on request 2 of 7, bytes:',len(calls[1]['input'][-1]['output'][1]['text'].encode()))
    one,two=rows['one']['id'],rows['two']['id']
    listing={'action':'list'}
    read=dict(action='read',ref=one)
    owner('IDLE','SPOOF',[reply(one),read,dict(send('IDLE','self')),dict(reply(one),to=sender)])
    assert not records()['one']['reply'] and [x[2] for x in h.records(tracks['IDLE'],'tool')]==[True,False,True,True]
    plan('DELAY',['work',listing,read,reply(one),reply(one),reply(two)])
    control('BUSY','DELAY')
    h.wait(lambda:['DELAY-result'] in h.records(busy,'held'))
    assert records()['one']['reply'] and not records()['one']['replyBoundary']
    owner('SENDER','PREMATURE',['work'])
    assert not records()['one']['replyBoundary']
    release('DELAY-result',False)
    h.wait(lambda:h.states(busy)==['completed']*2)
    print('compaction',h.records(busy,'compact'))
    assert records()['one']['reply']==reply(one)['body'] and not records()['two']['reply']
    assert h.records(busy,'compact') and [x[2] for x in h.records(busy,'tool')[-6:]]==[False]*4+[True]*2
    # Both participants are doing other work: no polling or mailbox call
    # by the originator. Disable mail for a complete ordinary turn while
    # an answer is available, then resume with the same enrolled identity.
    (home/'mail-off').touch()
    h.restart()
    owner('SENDER','OFF',['work'])
    assert not records()['one']['replyBoundary'] and ['OFF',False] in h.records(sender,'enabled')
    (home/'mail-off').unlink()
    h.restart()
    owner('SENDER','OTHER',['work']*3)
    assert records()['one']['replyBoundary'] and not records()['mid']['replyBoundary']
    h.restart()
    owner('SENDER','VERIFY',['work',listing,read,*[dict(action='read',ref=rows[k]['id']) for k in ('mid','missing')]])
    owner('BLOCKED','WITHHELD',[dict(action='read',ref=rows[k]['id']) for k in ('moved-author','stopped-author')])
    wires=check_wires()
    assert not {'PREMATURE','OFF'} & wires.keys()
    assert wires['OTHER']==[[{'ref':one,'from':busy,'kind':'answer'}]]
    calls=[r for t,r in map(json.loads,(home/'wire').read_text().splitlines()) if t=='OTHER']
    assert len(calls)==4 and isinstance(calls[1]['input'][-1]['output'],list)
    print('OTHER: one answer pointer on request 2 of 4, bytes:',len(calls[1]['input'][-1]['output'][1]['text'].encode()))
    assert wires['SPOOF']==[[]]
    [moved],[stopped]=wires['WITHHELD']
    assert 'body' not in moved and 'body' not in stopped
    assert moved['reason']=='pending: identity changed' and stopped['reason']=='pending: interrupted'
    assert wires['DELAY'][0]['items'][0]['reason']=='request unconfirmed'
    assert one in [x['ref'] for x in wires['DELAY'][0]['items']]
    assert wires['DELAY'][1][0]['body']==jobs[0]['body']
    page,[answer],[ambiguous],[failed]=wires['VERIFY']
    assert failed['reason']=='failed: unavailable' and failed['body']==rows['missing']['body']
    print('VERIFY:',[x['reason'] for x in page['items']],answer['reason'],ambiguous['reason'])
    assert answer['reply']==reply(one)['body'] and answer['reason']=='acknowledged by reply'
    assert answer['answerOffer']=='unconfirmed'
    assert 'reply' not in ambiguous and 'ambiguous' in ambiguous['reason']
    assert all('ageSeconds' in x and 'body' not in x for x in page['items'])
    assert {'pending: idle','failed: unavailable','failed: owner decision','pending: interrupted',
            'pending: identity changed','FYI unconfirmed','request unconfirmed'} <= {x['reason'] for x in page['items']}
    # Only the private disposable ledger is tampered with. Completed tool evidence is unchanged.
    with closing(sqlite3.connect(folder/'inbox.sqlite')) as c:
        c.execute("update mail set reply='FORGED_CANARY',replyBoundary=NULL where id=?",(one,))
        c.commit()
    owner('SENDER','ALTERED',['work',read])
    assert not records()['one']['replyBoundary']
    [altered]=check_wires()['ALTERED'][0]
    assert altered['reason']=='ambiguous reply' and 'reply' not in altered
    # A matching tool success alone must not be taken for a completed
    # exchange. Fail actual HTTP requests, not a mock of the mail hooks.
    def rejected(tag, who):
        thread=tracks[who]
        h.wait(lambda:[tag] in h.records(thread,'rejected') and h.states(thread)[-1] not in ('running','queued'))
        print(tag,'terminal state:',h.states(thread)[-1])
    for tag in ('BATCH','FAILNOTE','FAILREPLY'):
        begin(tag,['work']*6)
    unlisted=begin('UNLISTED')
    assert ['UNLISTED',False] in h.records(unlisted,'enabled')
    owner('SENDER','FORBIDDEN',[send('UNLISTED','denied')])
    assert h.records(sender,'tool')[-1][2] and 'denied' not in records()
    bulk=[send('BATCH','bulk'+str(i)) for i in range(13)]
    owner('IDLE','NEW',[*bulk,send('FAILNOTE','failure'),send('FAILREPLY','badreply')])
    owner('SENDER','ASK2',[send('BATCH','mixed')])
    rows=records()
    with closing(sqlite3.connect(folder/'inbox.sqlite')) as c:
        # Eight invalid proofs cannot starve the intact notes behind them.
        c.executemany("update mail set body='FORGED_CANARY' where clientKey=?",[(j['key'],) for j in bulk[:8]])
        c.commit()
    release('BATCH')
    release('FAILNOTE',False)
    rejected('FAILNOTE','FAILNOTE')
    plan('FAILREPLY',['work',reply(rows['badreply']['id'])])
    release('FAILREPLY',False)
    rejected('FAILREPLY','FAILREPLY')
    rows=records()
    assert rows['badreply']['reply'] and rows['failure']['boundary']
    assert not any(rows[j['key']]['boundary'] for j in bulk[:8])
    owner('IDLE','FAILCHECK',['work',*[dict(action='read',ref=rows[k]['id']) for k in ('failure','badreply','bulk0')]])
    wires=check_wires()
    print('FAILCHECK:',[[x.get('reason') for x in batch] for batch in wires['FAILCHECK']])
    assert [len(batch) for batch in wires['BATCH']]==[3,3]
    assert [m['body'] for batch in wires['BATCH'] for m in batch]==[j['body'] for j in bulk[8:]]+[rows['mixed']['body']]
    [note],[bad],[forged]=wires['FAILCHECK']
    assert 'unconfirmed' in note['reason'] or 'ambiguous' in note['reason']
    assert 'reply' not in bad and 'ambiguous' in bad['reason']
    assert 'body' not in forged
    # Both directions share one bounded batch; a stream of either kind
    # must not prevent the other from making progress.
    mixed=rows['mixed']['id']
    plan('MIX',['work']*3)
    control('SENDER','MIX')
    h.wait(lambda:['MIX'] in h.records(sender,'held'))
    owner('BATCH','BOTH',[reply(mixed),*[send('SENDER','mix'+str(i),'info') for i in range(4)]])
    release('MIX',False)
    h.wait(lambda:h.states(sender)[-1]=='completed')
    first,second=check_wires()['MIX']
    assert first[0]=={'ref':mixed,'from':tracks['BATCH'],'kind':'answer'}
    assert len(first)==3 and len(second)==2 and len({m['ref'] for m in first+second})==5
    assert all(m['kind']=='info' for m in first[1:]+second)
    # Reading an answer first must not also produce an unsolicited pointer.
    early=rows['bulk9']['id']
    owner('BATCH','DIRECT',[reply(early)])
    owner('IDLE','EARLYREAD',[dict(action='read',ref=early),'work'])
    assert records()['bulk9']['replyBoundary']
    # Confirmed answer exists, but the sender's pointer-bearing request fails.
    ref=rows['bulk8']['id']
    owner('BATCH','ANSWER',[reply(ref)])
    plan('FAILANSWER',['work'])
    control('IDLE','FAILANSWER')
    rejected('FAILANSWER','IDLE')
    assert records()['bulk8']['replyBoundary']
    owner('BATCH','CHECKBACK',[dict(action='read',ref=ref)])
    wires=check_wires()
    [[direct]]=wires['EARLYREAD']
    assert direct['ref']==early and direct['reply']==reply(early)['body']
    assert wires['FAILANSWER']==[[{'ref':ref,'from':tracks['BATCH'],'kind':'answer'}]]
    [check]=wires['CHECKBACK'][0]
    assert check['answerOffer']=='unconfirmed'
    assert 'FORGED_CANARY' not in json.dumps(wires)
    print('PASS: unlisted off, 8 invalid proofs skipped, 3+3 notes, 3+2 mixed; HTTP failures never prove receipt')
    # A real inherited child gets neither the private inputs nor the mail tool.
    owner('BUSY','FORK',[dict(title='Check separation',assignment='Check mail isolation.',
                               outcome='Report the private fixture result without any tools.')])
    h.wait(lambda:any(x[1]=='workerTools' for x in h.events()))
    h.wait(lambda:len(h.states(busy))==4 and h.states(busy)[-1]=='completed')
    assert all(not {'message','peer_mail'}.intersection(x[2]) for x in h.events() if x[1]=='workerTools')
    child=[w for t,w in map(json.loads,(home/'wire').read_text().splitlines()) if t=='CHILD']
    assert len(child)==1 and '_CANARY' not in json.dumps(child) and 'peer_mail' not in json.dumps(child)
    assert all(m.get('name')!='message' for m in child[0]['input'])
    [snapshot]=(h.base/'requests').glob('*/snapshot')
    assert b'_CANARY' not in snapshot.read_bytes() and b'peer_mail' not in snapshot.read_bytes()
    assert b'"name":"message"' not in snapshot.read_bytes() and b'"toolName":"message"' not in snapshot.read_bytes()

    # Reproduce #511: the note was claimed on the wire, then HTTP failed.
    # Reopening that old recipient run for reading or replying is never safe.
    def read_ref(ref):
        return dict(action='read',ref=ref)

    def reissue(ref):
        return dict(action='reissue',ref=ref)

    def errors(who,tag):
        return [x[2] for x in h.records(tracks[who],'tool') if x[0]==tag]

    def rundown(who,tag):
        found={}; op=listing
        for i in range(6):
            topic=tag+str(i)
            owner(who,topic,[op])
            [page]=check_wires()[topic]
            assert page['scope']=='current native session only'
            for m in page['items']:
                assert 'body' not in m and m['ref'] not in found
                found[m['ref']]=m
            if 'before' not in page:
                print(tag,'pages',i+1,'exchanges',len(found))
                return found
            op=dict(listing,before=page['before'])
        raise AssertionError('missing last page')

    h.restart()
    cases=['recover','interrupt','reject','move','partial','held']
    for k in cases:
        begin('MISS-'+k)
    question=send('MISS-recover','recover')
    owner('SENDER','QUESTIONS',[question,send('MISS-recover','notice','info'),
          *[send('MISS-'+k,k) for k in cases if k not in ('recover','partial')],
          *[send('BATCH','recent'+str(i),'info') for i in range(9)]])
    owner('BATCH','SEPARATE',[send('MISS-partial','partial')])
    assert not any(errors('SENDER','QUESTIONS'))
    for k in cases:
        tag='MISS-'+k
        release(tag,False)
        rejected(tag,tag)
    original=records()
    assert all(original[k]['boundary'] for k in cases)
    old={k:original[k]['id'] for k in cases+['notice']}
    miss=old['recover']; again=reissue(miss)
    owner('SENDER','STILL-FAILED',[again])
    assert errors('SENDER','STILL-FAILED')==[True]
    h.restart()
    first=rundown('SENDER','FIRST')
    assert first[miss]['unanswered'] and 'ambiguous' in first[miss]['reason'] and 'unanswered' not in first[old['notice']]
    owner('MISS-recover','MISSED',[listing,read_ref(miss),reply(miss),again])
    seen,[denied]=check_wires()['MISSED']
    assert seen['items'][-1]['ref']==miss and 'body' not in denied and errors('MISS-recover','MISSED')==[False,False,True,True]
    assert 'may have been seen' in denied['reason']
    # Simulate a different native file on this same enrolled thread. A thread
    # match alone discloses neither this reference nor whether it exists.
    with closing(sqlite3.connect(folder/'inbox.sqlite')) as c:
        c.execute("update mail set destination=json_set(destination,'$.file','previous') where id=?",(miss,)); c.commit()
        owner('MISS-recover','CHANGED-FILE',[listing,read_ref(miss),reply(miss)])
        private,hidden=check_wires()['CHANGED-FILE']
        assert hidden==[] and [x['ref'] for x in private['items']]==[old['notice']]
        assert errors('MISS-recover','CHANGED-FILE')[-1]
        owner('SENDER','STALE',[again])
        assert errors('SENDER','STALE')==[True]
        c.execute('update mail set destination=? where id=?',(original['recover']['destination'],miss)); c.commit()
    for k in ('interrupt','reject','partial','move'):
        owner('MISS-'+k,'READY-'+k,[])
    control('MISS-move','--switch-fixture')
    plan('HOLD',['work']); control('MISS-held','HOLD')
    h.wait(lambda:['HOLD'] in h.records(tracks['MISS-held'],'held'))
    plan('LATER',[]); control('MISS-held','LATER')
    h.wait(lambda:'queued' in h.states(tracks['MISS-held']))
    invalid=[dict(again,to=tracks['IDLE']),dict(again,key='override'),dict(again,body='other'),
             reissue(old['notice']),reissue(old['move']),reissue(old['held']),reissue(str(uuid.uuid4())),
             dict(question,key='reissue:'+miss),dict(question,key='fake',ref=miss)]
    owner('SENDER','INVALID',invalid+[read_ref(old['held']),read_ref(old['move'])])
    assert errors('SENDER','INVALID')==[True]*len(invalid)+[False,False]
    [held],[moved]=check_wires()['INVALID']
    assert held['reason'].startswith('ambiguous: held') and moved['reason'].startswith('ambiguous: identity changed')
    print('Rundown:',held['reason'],'vs',moved['reason'])
    control('MISS-held'); h.wait(lambda:'interrupted' in h.states(tracks['MISS-held']))
    owner('BATCH','IMPOSTOR',[again])
    assert errors('BATCH','IMPOSTOR')==[True]
    assert records()==original

    # Commit can fail after insertion. Neither a restart nor the same explicit
    # request may transmit it, allocate another replacement, or clear the root.
    plan('PARTIAL',[reissue(old['partial'])]); control('BATCH','PARTIAL')
    rejected('PARTIAL','BATCH')
    partial=records()['reissue:'+old['partial']]['id']
    h.restart()
    owner('BATCH','PARTIAL-CHECK',[reissue(old['partial']),read_ref(old['partial'])])
    owner('MISS-partial','NO-RETRY',[read_ref(partial),reply(partial)])
    assert errors('BATCH','PARTIAL-CHECK')==[True,False] and errors('MISS-partial','NO-RETRY')==[False,True]
    [pending]=check_wires()['PARTIAL-CHECK'][0]
    assert pending['unanswered'] and 'replacement unconfirmed' in pending['reason']
    assert not records()['reissue:'+old['partial']]['boundary']

    plan('RECOVER',['work']*2); control('MISS-recover','RECOVER')
    h.wait(lambda:['RECOVER'] in h.records(tracks['MISS-recover'],'held'))
    owner('SENDER','REISSUE',[again,again,dict(question,key='independent'),reissue(old['interrupt']),reissue(old['reject'])])
    assert errors('SENDER','REISSUE')==[False,True,False,False,False]
    release('RECOVER',False); h.wait(lambda:h.states(tracks['MISS-recover'])[-1]=='completed')
    rows=records(); new,interrupted,failed=[rows['reissue:'+old[k]]['id'] for k in ('recover','interrupt','reject')]
    [[replacement,independent]]=check_wires()['RECOVER']
    assert replacement['body']==independent['body']==question['body'] and replacement['ref']==new
    assert replacement['replaces']==miss and 'may have been seen' in replacement['caution'] and 'replaces' not in independent
    assert rows['recover']==original['recover']
    h.restart()
    open_rows=rundown('SENDER','OPEN')
    assert len(open_rows)==len(first)+1 and miss not in open_rows and open_rows[new]['replaces']==miss
    assert open_rows[new]['ageSeconds']>=first[miss]['ageSeconds']
    assert open_rows[new]['unanswered'] and open_rows[independent['ref']]['unanswered']
    for k,ref,tag in [('interrupt',interrupted,'STOP-REPLY'),('reject',failed,'FAIL-REPLY')]:
        who='MISS-'+k
        plan(tag,[read_ref(ref),reply(ref)]); control(who,tag)
        if k=='interrupt':
            h.wait(lambda:[tag+'-result'] in h.records(tracks[who],'held'))
            control(who); h.wait(lambda:h.states(tracks[who])[-1]=='interrupted')
        else:
            rejected(tag,who)
        assert records()['reissue:'+old[k]]['reply']
    owner('MISS-recover','RESPOND',[listing,read_ref(miss),reply(miss),reply(new),reply(new)])
    assert errors('MISS-recover','RESPOND')==[False,False,True,False,True]
    incoming,[protected]=check_wires()['RESPOND']
    assert 'body' not in protected and {x['ref'] for x in incoming['items']}=={new,independent['ref'],old['notice']}
    # A forged link or a conflicting answer cannot turn a successful tool
    # result into an acknowledgement. Only the exact matching proof counts.
    with closing(sqlite3.connect(folder/'inbox.sqlite')) as c:
        for column,fake,real in [('clientKey','reissue:'+independent['ref'],'reissue:'+miss),
                                 ('reply','FORGED_CANARY',reply(new)['body'])]:
            c.execute(f'update mail set {column}=? where id=?',(fake,new)); c.commit()
            tag='FORGE-'+column
            owner('SENDER',tag,['work',read_ref(miss),read_ref(new)])
            [root],[child]=check_wires()[tag]
            assert root['unanswered'] and child['unanswered'] and 'reply' not in child
            c.execute(f'update mail set {column}=? where id=?',(real,new)); c.commit()
    owner('SENDER','ONCE',['work']*2)
    h.restart()
    owner('SENDER','NO-DUP',['work',again,reissue(new),read_ref(miss),read_ref(new)])
    assert errors('SENDER','NO-DUP')==[False,True,True,False,False]
    wires=check_wires()
    assert wires['ONCE']==[[{'ref':new,'from':tracks['MISS-recover'],'kind':'answer'}]]
    [root],[child]=wires['NO-DUP']
    assert root['reissuedAs']==new and not root['unanswered'] and 'reply' not in root
    assert root['body']==child['body']==question['body'] and child['reply']==reply(new)['body']
    final=rundown('SENDER','FINAL')
    assert final.keys()==open_rows.keys() and [r for r in final if open_rows[r].get('unanswered') and not final[r]['unanswered']]==[new]
    assert all(final[r]['unanswered'] for r in (interrupted,failed,independent['ref']))
    assert all(records()[k]==original[k] for k in cases)
    control('MISS-recover','--switch-fixture')
    owner('SENDER','AFTER-MOVE',[read_ref(new)])
    [[closed]]=check_wires()['AFTER-MOVE']
    assert not closed['unanswered'] and 'reply' not in closed and 'withheld' in closed['reason']
    print('PASS: missed, held vs switched, partial restart, explicit recovery, independent same text, interrupted/failed/forged replies, one answer')

    for f in (h.base/'agent/sessions').rglob('*.jsonl'):
        assert b'_CANARY' not in f.read_bytes(),f
    for path in ('server.log','pi.log','events'):
        assert b'_CANARY' not in (home/path).read_bytes(),path
    for table in ['messages','turn_items','runs','threads']:
        assert not h.db.execute(f"select 1 from orchestration_v2_projection_{table} where instr(payload_json,'_CANARY')").fetchone()
    assert not (folder/'inbox.sqlite').stat().st_mode & 0o077
    print('Worker, restart and substituted response evidence verified.')
    print('Total serialized requests:',len((home/'wire').read_text().splitlines()))
    print('Disposable runtime PIDs:',*[x[2] for x in h.events() if x[1]=='runtime'])
    print('PASS: delayed answers, interruption, restart, forged replies, owner decision, provider switch, private traces')
