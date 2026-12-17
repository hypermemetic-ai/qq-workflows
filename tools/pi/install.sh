#!/bin/bash
# Reproduce the isolated Pi install on infer1. Never update a running version.
set -euo pipefail
[ "$#" = 0 ] || { echo "Usage: tools/pi/install.sh" >&2; exit 2; }
if [ -z "${QQ_JOB_TMP:-}" ]; then
  exec "$HOME/.local/bin/qq-job" -- "$(realpath "$0")"
fi
umask 077
source_dir=$(dirname "$(realpath "$0")")/runtime
base="$HOME/.local/share/qq-workflows/pi/runtime"
version=$(node -p 'require(process.argv[1]).version' "$source_dir/package.json")
target="$base/$version"
mkdir -p "$base"
exec 9>"$base/.install.lock"
flock 9
verify() {
  cmp "$source_dir/package.json" "$1/package.json"
  cmp "$source_dir/package-lock.json" "$1/package-lock.json"
  local actual
  actual=$(cd "$QQ_JOB_TMP" && env -i PATH="$PATH" HOME="$QQ_JOB_TMP" PI_OFFLINE=1 \
    PI_CODING_AGENT_DIR="$QQ_JOB_TMP/pi-verify" "$1/node_modules/.bin/pi" --version)
  [ "$actual" = "$version" ] || { echo 'Unexpected Pi runtime version.' >&2; exit 1; }
}
if [ ! -e "$target" ]; then
  stage=$(mktemp -d "$base/.install.XXXXXXXX")
  trap 'rm -rf -- "$stage"' EXIT
  cp "$source_dir/package.json" "$source_dir/package-lock.json" "$stage/"
  (cd "$stage" && npm ci --ignore-scripts --no-audit --no-fund --engine-strict \
    --cache "$QQ_JOB_TMP/npm" --registry=https://registry.npmjs.org)
  verify "$stage"
  mv -T "$stage" "$target"
fi
verify "$target"
printf 'Verified Pi %s at %s\n' "$version" "$target"
