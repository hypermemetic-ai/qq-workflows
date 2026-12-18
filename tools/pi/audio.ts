// One explicit Workflows Bash result, not a file or media browsing capability.
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { closeSync, constants as C, fstatSync, openSync, readSync, unlinkSync, writeFileSync } from "node:fs";
import { Socket } from "node:net";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { Type } from "typebox";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { familyPayload, guardedShell, investigationShell, projectName } from "./execution.ts";
import { Handoff, hash, requireOk, thread, type Grant, type Receipt } from "./handoff.ts";

const limit = 480044; // 10 s + canonical PCM header
const unavailable = "No verified WAV. Do not infer sound from this text.";
const script = `import os, stat, struct, subprocess, sys
pipe, scratch = sys.argv[1:3]
fd = os.open(pipe, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
if not stat.S_ISFIFO(os.fstat(fd).st_mode): sys.exit(125)
os.unlink(pipe)
os.set_blocking(fd, True)
rc = subprocess.run(sys.argv[3:], close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
if rc: sys.exit(rc if rc > 0 else 128-rc)
try:
    with os.fdopen(os.open(scratch+'/audio.wav', os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), 'rb') as f:
        s = os.fstat(f.fileno())
        if not (stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 1
                and 46 <= s.st_size <= ${limit} and s.st_size % 2 == 0): sys.exit(65)
        data = f.read(s.st_size + 1)
        header = struct.pack('<4sI8sIHHIIHH4sI', b'RIFF', s.st_size-8, b'WAVEfmt ',
                             16, 1, 1, 24000, 48000, 2, 16, b'data', s.st_size-44)
        if len(data) != s.st_size or data[:44] != header: sys.exit(65)
        if os.write(fd, data) != len(data): sys.exit(65)
except OSError: sys.exit(65)`;

// qq-job/slot can replace inherited descriptors. Rendezvous only in the
// private, masked request directory; unlink *before* spawning the producer.
export async function capture(store: Handoff, revision: number,
    run: (wrap: (command: string) => string) => Promise<{ isError?: boolean }>) {
  // A previous timed-out launcher must not find a later attempt's pipe.
  const pipe = join(store.dir, `media-${revision}-${randomUUID()}`);
  execFileSync("/usr/bin/mkfifo", ["-m", "600", pipe], {stdio:"ignore"});
  let reader: Socket | undefined, hold: number | undefined;
  try {
    const fd = openSync(pipe, C.O_RDONLY | C.O_NONBLOCK | C.O_NOFOLLOW);
    try {
      const info = fstatSync(fd);
      requireOk(info.isFIFO() && info.uid === process.getuid?.() && !(info.mode & 0o077) && info.nlink === 1);
      reader = new Socket({ fd, readable: true, writable: false });
    } catch (e) { closeSync(fd); throw e; }
    hold = openSync(pipe, C.O_WRONLY | C.O_NONBLOCK | C.O_NOFOLLOW);
    const chunks: Buffer[] = [];
    let size = 0;
    const end = new Promise<boolean>(resolve => {
      reader!.on("data", (chunk: Buffer) => {
        if ((size += chunk.length) <= limit) chunks.push(chunk);
        else reader!.destroy();
      }).once("end", () => resolve(true)).once("error", () => resolve(false)).once("close", () => resolve(false));
    });
    const result = await run(command => investigationShell(command, ["/usr/bin/python3", "-IB", "-c", script, pipe]));
    requireOk(!result.isError, unavailable);
    closeSync(hold); hold = undefined;
    requireOk(await end && size <= limit, unavailable);
    const data = Buffer.concat(chunks);
    describe(data);
    return data;
  } finally {
    if (hold !== undefined) closeSync(hold);
    reader?.destroy();
    try { unlinkSync(pipe); } catch (e) { if ((e as NodeJS.ErrnoException).code !== "ENOENT") throw e; }
  }
}

function describe(data: Buffer) {
  requireOk(data.length >= 46 && data.length <= limit && !(data.length % 2) &&
    data.toString("latin1",0,4) === "RIFF" && data.readUInt32LE(4) === data.length - 8 &&
    data.toString("hex",8,40) === "57415645666d74201000000001000100c05d000080bb00000200100064617461" &&
    data.readUInt32LE(40) === data.length - 44, unavailable);
  return {format:"wav-pcm16-mono-24000", bytes:data.length, sha256:hash(data)};
}
export type CheckedResult = {receipt: Receipt; result: string; media?: ReturnType<typeof describe>};
export const audioAllowed = (grant: Pick<Grant,"inspection"|"inbox">) => !projectName && !grant.inspection && !grant.inbox;

export function readAudio(store: Handoff, {receipt, media}: CheckedResult) {
  requireOk(media && audioAllowed(receipt) && store.revision() === receipt.revision && receipt.request === store.id, unavailable);
  store.current();
  const fd = openSync(join(store.dir, "media-" + receipt.revision), C.O_RDONLY | C.O_NOFOLLOW | C.O_NONBLOCK);
  try {
    const s = fstatSync(fd);
    requireOk(s.isFile() && s.uid === process.getuid?.() && s.nlink === 1 && !(s.mode & 0o077) &&
      s.size === media.bytes && s.size <= limit, unavailable);
    const data = Buffer.alloc(s.size);
    requireOk(readSync(fd, data) === s.size && isDeepStrictEqual(describe(data), media), unavailable);
    store.current();
    requireOk(store.revision() === receipt.revision);
    return data;
  } finally { closeSync(fd); }
}

// No raw artifact exists during work. Write once at return, then atomically
// publish the signed manifest *with* the text (but outside the trace receipt).
export function publishAudio(store: Handoff, returned: CheckedResult, data: Buffer, check: () => void) {
  const revision = returned.receipt.revision;
  const record = {...returned, media:describe(data)};
  check();
  const fd = openSync(join(store.dir,"media-" + revision), "wx", 0o600);
  try {
    try { writeFileSync(fd, data); } finally { closeSync(fd); }
    readAudio(store, record);
    check();
    requireOk(store.publish("result-" + revision, record));
    check();
  } catch (e) { store.retireMedia(revision); throw e; }
}

// A ticket belongs only to the immediately following foreground tool batch.
// Consume even on mismatch. Never mutate a serializable Pi message or payload.
export function foregroundPayload(pi: ExtensionAPI, parent: () => string | undefined) {
  let next: ((payload: any, ctx: ExtensionContext) => any) | undefined;
  const clear = () => { next = undefined; };
  pi.on("input", clear);
  pi.on("agent_end", clear);
  pi.on("session_shutdown", clear);
  pi.on("before_provider_request", (e, ctx) => {
    const ticket = next;
    clear();
    const fast = familyPayload(e.payload, ctx.model, parent());
    if (ticket) {
      try { return ticket(fast ?? e.payload, ctx) ?? fast; }
      catch { /* Retain the explicit text-only fallback on stale authority. */ }
    }
    return fast;
  });
  return (ctx: ExtensionContext, call: string, text: string, get: (live: ExtensionContext) => Buffer) => {
    const {signal, sessionManager: manager} = ctx;
    const id = manager.getSessionId(), file = manager.getSessionFile(), actor = thread();
    requireOk(!projectName && id && file && actor && signal && !signal.aborted && !next, unavailable);
    next = (p, live) => {
      if (live.signal !== signal || signal.aborted || thread() !== actor || live.hasPendingMessages() ||
          live.sessionManager.getSessionId() !== id || live.sessionManager.getSessionFile() !== file ||
          p.store !== false || p.prompt_cache_key !== id || !Array.isArray(p.input)) return;
      const index = p.input.findLastIndex((x: any) => x.type === "function_call_output" && x.call_id === call.split("|")[0]);
      if (index < 0 || p.input[index].output !== text || p.input.slice(index+1).some((x: any) => x.type !== "function_call_output")) return;
      const audio_url = "data:audio/wav;base64," + get(live).toString("base64");
      const item = {...p.input[index], output:[{type:"input_text",text}, {type:"input_audio",audio_url}]};
      return {...p, input:p.input.with(index, item)};
    };
  };
}

export const audioParameters = (parameters = guardedShell().parameters) =>
  Type.Object({...parameters.properties, wav:Type.Optional(Type.Boolean({description:
    "Ordinary work only. True runs read-only with private scratch. Write $QQ_JOB_TMP/audio.wav (canonical PCM16 mono 24 kHz, ≤10 s). No stdout/stderr. One per revision, also available to lead until acceptance."}))});

export function audioBash(pi: ExtensionAPI, store: Handoff,
    check: (ctx: ExtensionContext) => number, attach: ReturnType<typeof foregroundPayload>) {
  const bash = guardedShell();
  let active = false, clip: Buffer | undefined;
  pi.registerTool({...bash, defaultActive:false,
    parameters: audioParameters(bash.parameters),
    async execute(call,args,signal,update,ctx) {
      if (!args.wav) return bash.execute(call,args,signal,update);
      if (active || clip || signal?.aborted) throw Error(unavailable);
      active = true;
      try {
        const revision = check(ctx);
        // No streaming callback, Bash diagnostics, structured output or
        // thrown error may carry producer bytes into a trace or the UI.
        const data = await capture(store,revision,wrap => guardedShell(wrap).execute(call,args,signal));
        requireOk(!signal?.aborted && check(ctx) === revision);
        const text = "WAV requested; only assess sound if attached.";
        attach(ctx,call,text,live => {
          requireOk(check(live) === revision && !signal?.aborted);
          return clip = data;
        });
        return {content:[{type:"text",text}], details:undefined};
      } catch { throw Error(unavailable); }
      finally { active = false; }
    },
  });
  return () => { const data = clip; clip = undefined; return data; };
}
