#!/bin/bash
set -eu
: "${QQ_JOB_TMP:?run this test under qq-job}"
base="${QQ_PI_RUNTIME:-$HOME/.local/share/qq-workflows/pi/runtime/1.10.0}"
area=$(mktemp -d "$QQ_JOB_TMP/pi.XXXXXXXX")
cp "$(dirname "$0")"/{execution.ts,controls.ts,test-execution.mjs,test-controls.mjs} "$area"
cp "$(dirname "$0")"/../change_record.py "$(dirname "$0")"/test-record.mjs "$area"
cp "$(dirname "$0")"/{t3-controls.ts,mail.ts,test-t3-controls.mjs,background.ts,handoff.ts,audio.ts,worker.ts,checkpoint.ts,report.ts} "$area"
ln -s "$base/node_modules" "$area/node_modules"
cd "$area"
exec env -i HOME="$area" PI_CODING_AGENT_DIR="$area/agent" PATH="$PATH" TMPDIR="$area" \
  node test-execution.mjs
