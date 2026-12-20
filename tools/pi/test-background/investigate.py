"""Exercise actual overlapping shell bodies on disposable T3 and Pi. See run.py."""
import json
from pathlib import Path
import shutil
import subprocess


# Each shell writes only its own readiness file. The driver releases it
# through a separate file after *all* commands have crossed the barrier.
PROBE = """
import errno, os, sys, time
from pathlib import Path

key = sys.argv[1]
assert key in ('A','B','W') and Path('second').read_text() == 'worker-only'
assert not any(name.startswith('T3_MCP_') for name in os.environ)
if key == 'W':
    Path('writer').write_text('writer')
else:
    bundle = Path.home()/'.t3/workflow-support/instructions.json'
    assert bundle.is_char_device()  # /dev/null, possibly inaccessible on a nodev mount
    for path in (Path('second'), Path('.git/probe'), Path.home()/'probe'):
        try:
            path.write_text('leak')
        except OSError as exc:
            assert exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM), exc
        else:
            raise AssertionError(path)
scratch = Path(os.environ['QQ_JOB_TMP'])
assert scratch == Path(os.environ['TMPDIR'])
(scratch / ('ready-' + key)).touch()
limit = time.monotonic() + 28
while not Path('release-' + key).exists():
    assert time.monotonic() < limit
    time.sleep(.04)
print('Verified', key)
"""


def test(h):
    (h.work/'probe.py').write_text(PROBE)
    (h.home/'.t3/workflow-support/instructions.json').write_text(json.dumps(
        dict(version=1,projects={},documents=dict(private='Private fixture'),rules=[])))
    (h.work/'tools').mkdir()
    shutil.copy(h.src.parent.parent/'change_record.py',h.work/'tools')
    for order in ('WAB','ABW'):
        wave(h, order)
    print('PASS: guarded shells, exclusive writer, steering, cancellation, independent returns and offline Git')


def wave(h, order):
    writer_first = order.startswith('W')
    initial = 'BEGIN-CANARY:investigate-' + ('writer' if writer_first else 'shells')
    for name in ['writer', *('release-'+k for k in order)]:
        (h.work/name).unlink(missing_ok=True)

    def ready():
        return set(h.home.parent.glob('probe.*/**/ready-*'))

    old = ready()
    parent = h.owner_thread(initial)

    def send(message):
        h.run(h.node, h.src/'send.mjs', h.binary, str(h.port), parent, message)

    def settled():
        return set(h.states(parent)) == {'completed'}

    h.wait(lambda: settled() and h.records(parent,'started'))
    first, failed = h.records(parent,'started')[0]
    assert len(first) == (1 if writer_first else 2) and not failed
    h.wait(lambda: len(ready()-old) == len(first))
    send('OVERLAP')
    h.wait(lambda: settled() and len(h.records(parent,'started')) == 2)
    calls, refused = h.records(parent,'started')[1]
    assert refused and len(set(calls)) == 3 and len(h.records(parent,'delegated')) == 3
    request = dict(zip(order,calls,strict=True))
    folders = {k:h.base/'requests'/r for k,r in request.items()}

    def read(k, name):
        return json.loads((folders[k]/name).read_text().split('\n',1)[1])

    children = {k:read(k,'grant')['childThreadId'] for k in order}
    h.wait(lambda: len(ready()-old) == 3)
    assert len({f.parent for f in ready()-old}) == 3
    assert {f.name for f in ready()-old} == {'ready-'+k for k in order}
    assert len(set(children.values())) == 3
    for k,c in children.items():
        assert read(k,'grant').get('inspection') == (None if k=='W' else 'investigate')
        assert h.states(c) == ['running'] and not h.records(c,'verified')
    assert (h.work/'writer').read_text() == 'writer' and (h.work/'second').read_text() == 'worker-only'
    assert not (h.home/'probe').exists() and not (h.work/'.git/probe').exists()
    print(order, 'three active shell commands in separate scratch dirs, second writer refused',flush=True)

    gitdir = h.home/('git-'+parent)
    h.run('git','--git-dir',gitdir,'--work-tree',h.work,'init','-q')
    h.run('git','--git-dir',gitdir,'--work-tree',h.work,'add','writer')
    if writer_first:
        for k in 'AB':
            (h.work/('release-'+k)).touch()
        h.wait(lambda: all(h.records(children[k],'held') for k in 'AB'))
        send('CONTROL')
        h.wait(lambda: settled() and (folders['B']/'revoked').exists())
        assert [k for k in order if (folders[k]/'steer-1').exists()] == ['A']
        assert not (folders['B']/'result-0').exists()
    acceptance = 'AW' if writer_first else 'WAB'
    for i,k in enumerate(acceptance):
        if writer_first and k == 'A':
            (h.home/('go-'+children[k])).touch()
        else:
            (h.work/('release-'+k)).touch()
        final = i == len(acceptance)-1
        h.wait(lambda: settled() and (h.records(parent,'committed') if final else
                                     len(h.records(parent,'held-commit')) == i+1))
        assert h.records(parent,'accepted')[i] == [request[k]]
        if not final:
            assert h.states(children[acceptance[-1]]) == ['running']
    assert not (h.home/'commit-attempt').exists()
    record = h.run('env','GIT_DIR='+str(gitdir),'T3CODE_HOME='+str(h.home/'offline'),
                   'python3','-IB','tools/change_record.py','show','HEAD')
    jobs = json.loads(record.split('\n',1)[1])['work']
    assert [j['request'] for j in jobs] == [request[k] for k in acceptance]
    assert [j['revision'] for j in jobs] == ([1,0] if writer_first else [0,0,0])
    print(order, 'accepted', acceptance, 'and verified Git archive',flush=True)
    if not writer_first:
        # No owner change between a reviewed writer and this fresh probe.
        # Neither path may reuse the earlier writer to publish a later check.
        h.wait(lambda: settled() and h.records(parent,'new-wave-refused'))
        assert h.records(parent,'accepted')[-1][0] not in calls
        denied = subprocess.run(['python3','-IB','tools/change_record.py','--pi-session',read('A','grant')['parentFile'],
                                 'commit','-m','Wrong wave'],env=h.env,cwd=h.work,capture_output=True,timeout=10)
        assert denied.returncode and b'Read-only work cannot authorize' in denied.stderr, denied.stderr
        print('New investigation cannot publish using a previously reviewed writer')
