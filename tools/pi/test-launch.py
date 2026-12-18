"""Offline launcher regression. Run with python -IB in a job with QQ_JOB_TMP."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
runtime = Path('.local/share/qq-workflows/pi/runtime/1.10.0')
source = Path(os.environ.get('QQ_PI_RUNTIME', Path.home() / runtime)).resolve(strict=True)
with tempfile.TemporaryDirectory(dir=os.environ['QQ_JOB_TMP'], prefix='Pi test ') as tmp:
    home = Path(tmp).resolve()
    target = home / runtime
    target.parent.mkdir(parents=True)
    if os.name == 'nt':
        shutil.copytree(source, target)  # No symlink privilege needed.
    else:
        target.symlink_to(source, target_is_directory=True)
    env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT') if k in os.environ}
    env.update(dict.fromkeys(('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'TMPDIR'), str(home)))
    cmd = [sys.executable, '-IB', here / 'pi-architect']

    def launch(*args, stdin=b''):
        return subprocess.run([*cmd, *args], input=stdin, capture_output=True, cwd=home, env=env, timeout=30)

    version = launch('--version')
    assert version.returncode == 0 and version.stdout.strip() == b'1.10.0' and not version.stderr, version
    print('Pi 1.10.0, exit 0')
    rpc = launch('--mode', 'rpc', '--no-session', '--offline', '--no-approve',
                 stdin=b'{"id":"probe","type":"get_state"}\n')
    assert rpc.returncode == 0 and not rpc.stderr, rpc
    response = json.loads(rpc.stdout)
    state = response.pop('data')
    assert response == dict(id='probe', type='response', command='get_state', success=True), response
    assert state['model']['provider'] == 'openai-codex' and state['model']['id'] == 'gpt-6.3-astra'
    assert state['thinkingLevel'] == 'xhigh' and not state['isStreaming'] and not state['isCompacting']
    assert state['messageCount'] == state['pendingMessageCount'] == 0 and not state.get('sessionFile')
    assert not any(home.rglob('*.jsonl'))
    print('get_state only: openai-codex/gpt-6.3-astra xhigh, idle, 0 messages, no session file, EOF exit 0')
    denied = launch('--mode', 'rpc', '--extension', str(home / 'missing.ts'))
    assert denied.returncode == 1 and not denied.stdout, denied
    assert denied.stderr.strip() == b'Pi Workflows: missing T3 permission bridge.', denied
    print('Ordinary RPC: missing T3 permission bridge, exit 1')
