// The calling Bash is already a qq-job. Do not nest one. Exercise the real
// slot, collector and investigation namespace, without starting a Pi session.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readdirSync, readFileSync } from "node:fs";
import { capture } from "./audio.ts";

const dir = process.cwd(), store = {dir};
assert.ok(dir.startsWith(process.env.QQ_JOB_TMP + "/"));
assert.match(readFileSync("/proc/self/cgroup","utf8"),/qqjobs.slice\/qq-job-|slot-.*\.scope/);
for (const [kind,code] of Object.entries({ok:0, symlink:65, link:65, fifo:65, invalid:65, malformed:65,
                                         large:65, exit:17, cancel:143})) {
  const producer = `test ! -w . && test -w "$QQ_JOB_TMP" && ! compgen -G "$PWD/media-0-*" >/dev/null && test -z "$T3_MCP_SECRET" || exit 66
/usr/bin/python3 -IB - ${kind} <<'PY'
import os, sys, wave, signal
from pathlib import Path
assert not any(int(i)>2 and os.path.exists('/proc/self/fd/'+i) for i in os.listdir('/proc/self/fd'))
d=Path(os.environ['QQ_JOB_TMP']); target=d/'audio.wav'; kind=sys.argv[1]
with wave.open(str(target),'wb') as f:
    f.setnchannels(1); f.setsampwidth(2); f.setframerate(22050 if kind=='invalid' else 24000)
    f.writeframes(bytes([123,0])*(240001 if kind=='large' else 240000))
sys.stdout.buffer.write(b'WAV_SENTINEL_TEE'+target.read_bytes());sys.stdout.buffer.flush()
sys.stderr.write('WAV_SENTINEL_TEE');sys.stderr.flush()
if kind=='link': os.link(target,d/'b')
if kind=='symlink': os.rename(target,d/'a'); os.symlink(d/'a',target)
if kind=='fifo': target.unlink(); os.mkfifo(target)
if kind=='malformed': target.write_bytes(b'?'*480044)
if kind=='exit':sys.exit(17)
if kind=='cancel': os.kill(os.getpid(),signal.SIGTERM)
PY`;
  let outcome;
  const job = capture(store,0,async wrap => {
    const command = wrap(producer);
    const child = spawn(process.env.HOME+"/.local/bin/slot", ["/bin/bash","-lc",command],
      {env:{...process.env,SLOT_LANE:"light",T3_MCP_SECRET:"hidden"},stdio:["ignore","pipe","pipe"]});
    let a=0,b="";
    child.stdout.on("data",d=>a+=d.length);child.stderr.on("data",d=>b+=d.toString());
    const [status]=await once(child,"close");
    outcome={status,stdout:a,stderr:b.length};
    return {isError:status!==0};
  });
  if(code) await assert.rejects(job,/No verified WAV/);
  else assert.ok((await job).subarray(44).equals(Buffer.alloc(480000,Buffer.from([123,0]))));
  assert.deepEqual(outcome,{status:code,stdout:0,stderr:0},kind);
  assert.ok(!readdirSync(dir).some(s=>s.startsWith("media-0-")));
}
console.log("Private pipe: real slot + sandbox, 480044 bytes; links, FIFO, invalid, malformed, oversized, failure, cancellation discarded.");
