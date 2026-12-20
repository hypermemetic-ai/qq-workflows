#!/bin/bash
set -eu
: "${QQ_JOB_TMP:?run this test under qq-job}"
base="${QQ_PI_RUNTIME:-$HOME/.local/share/qq-workflows/pi/runtime/1.10.0}"
area=$(mktemp -d "$QQ_JOB_TMP/pi.XXXXXXXX")
cp "$(dirname "$0")"/{execution.ts,controls.ts,test-execution.mjs,test-controls.mjs} "$area"
cp "$(dirname "$0")"/../change_record.py "$(dirname "$0")"/test-record.mjs "$area"
cp "$(dirname "$0")"/{t3-controls.ts,instructions.ts,mail.ts,test-t3-controls.mjs,background.ts,handoff.ts,audio.ts,worker.ts,fork.ts,checkpoint.ts,report.ts} "$area"
mods=$(realpath "$base/node_modules")
ln -s "$mods" "$area/node_modules"
cp "$(dirname "$0")"/{test-fork,test-handoff}.mjs "$area"
cp "$(dirname "$0")"/{CONTROLS,PROFILE}.md "$area"
mkdir "$area/fork"
cp "$(dirname "$0")"/{codex-route,precompute}.ts "$area/fork"
if [[ ${1:-} == work || ${1:-} == programme ]]; then
  # Already inside a job. Only this fixture can start the real local reader.
  root="$area/fork/projects/qq-workflows"
  mkdir -p "$root"/{.git,tools/pi,skills/t3-openspec-architect/scripts} "$area/fork"/{.git,.local/bin}
  cp "$area/change_record.py" "$root/tools"
  cp "$(dirname "$0")"/rundown.py "$root/tools/pi"
  cp "$(dirname "$0")"/../../skills/t3-openspec-architect/scripts/work_programme.py "$root/skills/t3-openspec-architect/scripts"
  cd "$area/fork"
  cat > .local/bin/qq-job <<'SH'
#!/bin/sh
set -eu
[ "$1" = -- ] && [ "$2" = python3 ] && [ "$3" = -IB ] && [ "$SLOT_LANE" = light ] &&
  [ "$4" = "$HOME/projects/qq-workflows/skills/t3-openspec-architect/scripts/work_programme.py" ] || exit 125
shift
exec "$@"
SH
  chmod 700 .local/bin/qq-job
  exec env -i HOME="$PWD" PI_CODING_AGENT_DIR="$PWD/agent" PATH="$PATH" TMPDIR="$PWD" PI_OFFLINE=1 \
    node --permission --allow-child-process --allow-fs-read="$area" --allow-fs-read="$mods" --allow-fs-write="$PWD" ../test-fork.mjs programme
fi
cd "$area"
if [[ ${1:-} == offline || ${1:-} == fork ]]; then
  mkdir -p fork/projects/qq-workflows/.git fork/.git
  (cd fork && env -i HOME="$PWD" PI_CODING_AGENT_DIR="$PWD/agent" PATH="$PATH" TMPDIR="$PWD" PI_OFFLINE=1 \
    node --permission --allow-fs-read="$area" --allow-fs-read="$mods" --allow-fs-write="$PWD" ../test-fork.mjs)
  if [[ $1 == fork ]]; then exit; fi
  mkdir -p .git projects/qq-workflows/.git
  env -i HOME="$area" PI_CODING_AGENT_DIR="$area/agent" PATH="$PATH" TMPDIR="$area" PI_OFFLINE=1 \
    node --permission --allow-fs-read="$area" --allow-fs-read="$mods" --allow-fs-write="$area" test-execution.mjs
  exec env -i HOME="$area" PATH="$PATH" TMPDIR="$area" python3 -IB - <<'PY'
from pathlib import Path
import os, sys
root = Path.cwd()
sys.path.insert(0, str(root))
import change_record
os.chdir(root/'projects/qq-workflows')
path, = (root/'linked').glob('*.jsonl')
design = change_record.pi_capture(path, detailed=True, publishing=True)
job, = design['work']
assert job['revision'] == 1 and job['continues'] != job['request']
assert job['inherited'] == [design['design']['first']]
original = path.read_text()
path.write_text(original.replace('"continues":"'+job['continues'][:12]+'"', '"continues":"'+job['request']+'"'))
try: change_record.pi_capture(path, detailed=True, publishing=True)
except ValueError as e: assert 'continuation' in str(e)
else: raise AssertionError('altered continuation accepted')
print('Capture verified current owner, prior link, corrected receipt; altered link denied.')
PY
fi
exec env -i HOME="$area" PI_CODING_AGENT_DIR="$area/agent" PATH="$PATH" TMPDIR="$area" \
  node test-execution.mjs
