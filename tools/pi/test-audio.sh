#!/bin/bash
set -euo pipefail
: "${QQ_JOB_TMP:?run inside qq-job}"
area=$(mktemp -d "$QQ_JOB_TMP/audio.XXXXXXXX")
mods=$(realpath "${QQ_PI_RUNTIME:-$HOME/.local/share/qq-workflows/pi/runtime/1.10.0}/node_modules")
cp "$(dirname "$0")"/{audio,background,execution,handoff,worker,fork,report,checkpoint}.ts "$area"
cp "$(dirname "$0")"/test-audio*.mjs "$area"
cp "$(dirname "$0")"/../change_record.py "$(dirname "$0")"/rundown.py "$area"
if [[ ${1:-} == mixed ]]; then
  git show e90647fbf45c8842337dc854faaa69b923b59bca:tools/pi/worker.ts > "$area/old-worker.ts"
fi
cd "$area"
ln -s "$mods" node_modules
if [[ ${1:-} == pipe ]]; then exec node test-audio-pipe.mjs; fi
mkdir -p projects/qq-workflows/.git .t3/userdata
# Scripted streams and the actual serializer, never the network, subprocesses
# or a credential helper. Only the Bash/pipe boundary is substituted.
env -i HOME="$area" PATH="$PATH" TMPDIR="$area" PI_OFFLINE=1 PI_CODING_AGENT_DIR="$area/agent" \
  node --permission --allow-fs-read="$area" --allow-fs-read="$mods" --allow-fs-write="$area" test-audio.mjs
env -i HOME="$area" PATH="$PATH" TMPDIR="$area" python3 -IB - <<'PY'
import os, sys
from pathlib import Path
root = Path.cwd()
sys.path.insert(0,str(root))
import change_record, rundown
os.chdir(root/'projects/qq-workflows')
path, = (root/'sessions').glob('*.jsonl')
work, = change_record.pi_capture(path,detailed=True,publishing=True)['work']
result = rundown.signed(rundown.PI/'requests'/work['request'], 'result-0')
assert work['digest'] == result['receipt']['digest'] and result['media']['bytes'] == 480044
print('Verified change_record and work_history signature reader after acceptance.')
PY
