"""Disposable T3 and installed Pi with intercepted Codex request bodies. See run.py."""
import hashlib
import json
from pathlib import Path
import subprocess


def test(h):
    parent = json.loads(h.run(h.binary, 'thread', 'start', '.', 'BEGIN-CANARY:parallel',
                             '--provider', 'piWorkflows', '--model', 'openai-codex/gpt-6.3-astra', '--json'))['threadId']
    def send(message):
        h.run(h.node, h.src/'send.mjs', h.binary, str(h.port), parent, message)

    def settled():
        return set(h.states(parent)) == {'completed'}

    h.wait(lambda: settled() and h.records(parent, 'fanout'), 45)
    requests, = h.records(parent, 'fanout')[0]
    assert len(set(requests)) == 6 and len(h.records(parent, 'delegated')) == 6
    folders = {k:h.base/'requests'/r for k,r in zip('ABCDEF',requests,strict=True)}
    def entry(k, name):
        return json.loads((folders[k]/name).read_text().split('\n',1)[1])
    grants = {k:entry(k,'grant') for k in folders}
    children = {k:g['childThreadId'] for k,g in grants.items()}
    assert len(set(children.values())) == 6
    h.wait(lambda: all(h.records(c,'held') for c in children.values()), 35)
    for k,c in children.items():
        assert h.records(c,'reader') == [[k]] and h.states(c) == ['running']
        assert grants[k]['inspection'] == ('review' if k=='F' else 'read-only')
        assert entry(k,'claim')['thread'] == c
        assert entry(k,'snapshot')['history'] == entry('A','snapshot')['history']
    print('Held six distinct readers on one inherited history; sixth regular and second spare refused', flush=True)
    # Use the production per-request selector, not a fixture extension.
    directory = h.home/'.local/state/codex-route/pi-fast'
    directory.mkdir(mode=0o700, parents=True)
    project = (h.home/'id').read_text().strip()
    def marker(project, thread):
        return directory/hashlib.sha256(f'{project}\0{thread}'.encode()).hexdigest()
    scope = marker(project, parent)
    marker(project, children['A']).touch(mode=0o600)
    scope.symlink_to(marker(project, children['A']))
    send('SIDE')
    h.wait(lambda: h.states(parent) == ['completed']*2)
    scope.unlink()
    marker('foreign', parent).touch(mode=0o600)
    scope.touch(mode=0o600)
    scope.chmod(0o644)
    send('CONTROL')
    h.wait(lambda: h.states(parent) == ['completed']*3 and (folders['C']/'revoked').exists())
    assert [k for k,p in folders.items() if (p/'steer-1').exists()] == ['A']
    assert not (folders['C']/'result-0').exists()
    assert len(h.records(parent, 'delegated')) == 6
    def release(key):
        (h.home/('go-'+children[key])).touch()
    def findings():
        return [x for group in h.records(parent,'findings') for x in group]
    def tiers(thread):
        requests = h.records(thread,'tier')
        assert requests and all([model,effort] == ['gpt-6.3-astra',h.effort] for model,effort,_ in requests)
        return [tier for _,_,tier in requests]
    assert set(tiers(parent)) == {'default'}
    start = len(tiers(parent))
    scope.chmod(0o600)
    release('B')
    h.wait(lambda: h.records(parent,'refused-commit') and settled())
    assert findings() == ['B'] and h.states(children['B']) == ['completed']
    assert h.states(children['A']) == ['running'] and not h.records(children['A'],'released')
    print('B checked and accepted while A blocked; owner turn, targeted steer and cancellation passed', flush=True)
    # A later independent dispatch must keep intervening owner turns, not
    # replay B's result, an earlier steer or the refused report to its sibling.
    send('LATER')
    h.wait(lambda: len(h.records(parent,'delegated')) == 7 and settled())
    task = h.records(parent,'delegated')[-1][0]
    folders['G'] = h.base/'requests'/task.split('qq-exec-')[-1][:36]
    children['G'] = entry('G','grant')['childThreadId']
    h.wait(lambda: h.records(children['G'],'held'))
    prefix, later = (entry(k,'snapshot')['history'] for k in 'AG')
    assert later[:len(prefix)] == prefix and len(later) > len(prefix)
    tail = later[len(prefix):]
    assert [m['role'] for m in tail if m['role']=='user'] == ['user']*3
    assert all(word in json.dumps(tail) for word in ('SIDE','CONTROL','LATER','Owner answered'))
    assert all(word not in json.dumps(tail) for word in ('Finding B','Check A again','Do not mix reports'))
    print('Staggered fork: common complete prefix',len(prefix),'messages; exact additional tail',len(tail),flush=True)
    assert tiers(children['B']) == ['default','priority'] and tiers(children['G']) == ['priority']
    assert set(tiers(parent)[start:]) == {'priority'}
    end = len(tiers(parent))
    scope.unlink()
    release('G')
    h.wait(lambda: (folders['G']/'revoked').exists() and settled())
    assert not (folders['G']/'result-0').exists() and h.records(children['G'],'error')[0][0] == 'read'
    for k in 'DEF':
        release(k)
    h.wait(lambda: sorted(findings()) == list('BDEF') and settled(), 25)
    scope.touch(mode=0o600)
    again = len(tiers(parent))
    release('A')
    h.wait(lambda: len(h.records(parent,'refused-commit')) == 2 and settled(), 25)
    assert sorted(findings()) == list('ABDEF') and not (h.home/'commit-attempt').exists()
    assert 'cannot authorize publication' in h.records(parent,'refused-commit')[-1][0]
    assert entry('A','result-1')['receipt']['revision'] == 1
    wire = [items for _,_,items in map(json.loads,(h.home/'wire').read_text().splitlines())]
    workers = [items for items in wire if any(role=='user' and text.startswith('[Architect] Assignment:') for role,text in items)]
    assert not any('Finding ' in text for items in workers for _,text in items)
    stagger = next(items for items in workers if 'Assignment: Inspect G' in items[-1][1])
    assert [s for role,s in stagger if role=='user'][1:-1] == ['SIDE','CONTROL','LATER']
    assert sum(any('Correction 1: Check A again.' in text for _,text in items) for items in workers) >= 1
    assert set(tiers(parent)[end:again]) == {'default'} and set(tiers(parent)[again:]) == {'priority'}
    assert tiers(children['A'])[0] == 'default' and set(tiers(children['A'])[1:]) == {'priority'}
    assert tiers(children['G']) == ['priority','default']
    print('Router selection: wrong family/project, symlink and public marker ignored; parent, active and new readers followed Fast, standard and Fast again')
    print(len(wire),'serialized requests; wakes:',h.records(parent,'findings'),flush=True)
    parent_path = Path(grants['A']['parentFile'])
    reader = ['python3','-IB',h.src.parent.parent/'change_record.py','--pi-session',parent_path]
    digest = h.run(*reader,'capture').split()[-1]
    h.run(*reader,'check', digest)
    work = json.loads(h.run(*reader,'show',digest))['work']
    assert [job['thread'] for job in work] == [entry(k,'result-'+str(int(k=='A')))['receipt']['worker'] for k in 'BAFED']
    def refused(*args):
        return subprocess.run([*reader,*args],cwd=h.work,env=h.env,capture_output=True,timeout=10)
    denied = refused('commit','-m','Wrong work')
    assert denied.returncode and b'Read-only work cannot authorize' in denied.stderr
    raw = parent_path.read_bytes()
    try:
        rows = [json.loads(row) for row in raw.splitlines()]
        result = next(e['message'] for e in rows if e.get('message',{}).get('details',{}).get('acceptedOwner'))
        result['details']['request'] = requests[0]
        parent_path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        assert refused('capture').returncode != 0
    finally:
        parent_path.write_bytes(raw)
    h.run(*reader,'check',digest)
    print('PASS: out-of-order acceptance, five distinct verified records, no publication or mixed evidence')
