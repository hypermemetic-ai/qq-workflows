#!/bin/bash
# Fresh Node processes, private SQLite files, installed SDK, no T3 or provider.
set -euo pipefail
: "${QQ_JOB_TMP:?run this test under qq-job}"
umask 077
area=$(mktemp -d "$QQ_JOB_TMP/mail.XXXXXXXX")
mods=$(realpath "${QQ_PI_RUNTIME:-$HOME/.local/share/qq-workflows/pi/runtime/1.10.0}/node_modules")
cp "$(dirname "$0")"/{mail,execution,t3-controls,instructions,controls,background,handoff,audio,worker,fork,checkpoint,report}.ts "$(dirname "$0")"/test-mail.mjs "$area"
cd "$area"
ln -s "$mods" node_modules
mkdir -p projects/{qq-workflows,alpha,beta}/.git .t3/{caches,userdata,workflow-support}
# Each launcher binds a different immutable project profile at module load.
for project in alpha beta; do mkdir "$project"; cp ./*.ts "$project"; done
run() {
  env -i HOME="$area" PATH="$PATH" TMPDIR="$area" PI_OFFLINE=1 PI_CODING_AGENT_DIR="$area/agent" \
    node --permission --allow-fs-read="$area" --allow-fs-read="$mods" --allow-fs-write="$area" test-mail.mjs "$1"
}
for phase in before after intake; do
  code=0; run "$phase" || code=$?
  [[ $code == 70 ]] || exit 1
done
run verify
