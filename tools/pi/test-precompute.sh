#!/bin/bash
# No launcher, server or credential store. Deny network independently of fetch.
# Optionally pass the private Workflows thread ID to check the production gate.
set -euo pipefail
: "${QQ_JOB_TMP:?run this test under qq-job}"
area=$(mktemp -d "$QQ_JOB_TMP/precompute.XXXXXXXX")
mods=$(realpath "${QQ_PI_RUNTIME:-$HOME/.local/share/qq-workflows/pi/runtime/1.10.0}/node_modules")
cp "$(dirname "$0")"/{precompute.ts,execution.ts,codex-route.ts,codex-route.py,test-precompute.mjs} "$area"
cd "$area"
mkdir .git # bound SDK ancestor discovery to this disposable home
ln -s "$mods" node_modules
env -i HOME="$area" PATH="$PATH" TMPDIR="$area" python3 -IB - <<'PY'
import base64, json, runpy, time
from pathlib import Path
request = runpy.run_path('codex-route.py')['request']
identity = 'synthetic'
raw = json.dumps({'https://api.openai.com/auth': {'chatgpt_account_id': identity}}).encode()
token = 'a.' + base64.urlsafe_b64encode(raw).decode() + '.b'
home = Path.cwd()
(home/'auth.json').write_text('{}')
(home/'auth.json').chmod(0o600)
(home/'settings').write_text('{"providerInstances":{"x":{"driver":"codex","config":{}}}}')
refreshed = []
router = dict(SETTINGS=home/'settings',INSTANCE='x',current=lambda _: 'a',ACCOUNTS={'a': (home,)},
              tokens=lambda _: (token,identity,expires), EXCLUDE=home/'exclude',STATE=home,REFRESH_BEFORE=60,
              refresh=lambda *_: refreshed.append(True))
now = int(time.time())
for expires, rejected in [(now-1,None),(now+30,None),(now+1000,{'digest':'x'})]:
    try: request(router,rejected,peek=True)
    except ValueError: pass
    else: raise AssertionError('unsafe peek')
assert request(router,None,peek=True)['account'] == identity
assert not refreshed and not (home/'lock').exists()
expires = now + 30
assert request(router,None)['account'] == identity and refreshed == [True]
print('Synthetic helper: expired/near-expiry/retry refused before lock; foreground refresh unchanged.')
PY
exec env -i HOME="$area" PATH="$PATH" TMPDIR="$area" PI_OFFLINE=1 PI_CODING_AGENT_DIR="$area/agent" \
  node --permission --allow-fs-read="$area" --allow-fs-read="$mods" --allow-fs-write="$area" test-precompute.mjs "${1:-}"
