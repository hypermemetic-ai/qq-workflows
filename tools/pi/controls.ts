// Parent-only operations. No free-form shell, executable, ref, path or service arguments.
import { execFile, spawn } from "node:child_process";
import { lstatSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { requireReviewed } from "./background.ts";
import { forkPrivate, privateSuffix, record, type Seat } from "./fork.ts";
import { Handoff, deliveries, hash, thread, topicRepository, type Receipt } from "./handoff.ts";
import { currentName, gitTool, guard, historyTool, projectName, reviewTool, scrub, trustedWorkspace } from "./execution.ts";

const result = (text: string, details = {}) => ({content: [{type:"text" as const, text}], details});
function requireCondition(ok: unknown, message: string): asserts ok {
  if (!ok) throw new Error(message);
}

function requireLive(ctx: ExtensionContext, signal?: AbortSignal) {
  const session = ctx.sessionManager.getSessionFile();
  requireCondition(session && trustedWorkspace(ctx.cwd, session), "Expected an authorized Pi session.");
  requireCondition(!signal?.aborted, "Control interrupted. Check for prior effects.");
  requireCondition(!ctx.hasPendingMessages(), "Reconcile queued input first.");
}

// Only fixed diagnostics may leave the guard. Git, hooks and exception
// messages can include private URLs, argv, paths or pieces of a transcript.
const safeReasons = new Set([
  "Remove sensitive text from the commit description", "Supply a one-line change description",
  "Pi design or evidence changed", "Wrong Pi session", "Expected a Pi record",
  "Pi branch changed during recording", "Unknown first design entry", "Mismatched Pi task control",
  "Mismatched Pi control name", "Mismatched Pi correction", "Mismatched Pi review or completion",
  "Reconcile edited design history in a fresh turn", "No delivered checked Pi work after the current owner input",
  "Expected one Workflow-Record trailer. Try the recorded child commit", "Record does not match Git subject and tree",
  "Pi work identity or digest changed", "Missing final verification on Pi worker", "Damaged record",
  "Project destination changed", "Project base changed", "Accepted staged work changed", "Topic already published",
  "Name exactly the accepted paths", "Expected ordinary text files", "Changed blobs exceed 16 MiB",
  "Required project draft check unavailable", "Required draft checks unavailable", "Remote main moved",
  "Direct main delivery not authorized", "Commit already recorded. Use push with that commit",
  "Push unconfirmed. Reconcile before pushing this same commit again", "No registered project lead", "Wrong project lead",
  "Local commit needs reconciliation", "Check remote before retrying", "Project run stopped or replaced",
]);
const workReasons = new Set([
  "Cite a fresh direct owner event and explain the change of decision.",
  "Cite a returned receipt:<full-uuid>:<revision> for this primary.",
  "Record the actual outcome in detail, clear next, and cite a returned receipt or successful check.",
  "Expected id, title, status, detail, next and sources.", "Supply current evidence.",
  "Explain the rejection.", "Unknown work ID.", "Unknown event.", "Unknown owner event.",
  "Expected revision and changed items.", "Do not close with a remaining check.", "Invalid page.",
  "Check active work before finishing.", "Read the current review before finishing.",
  "Incomplete review. Reconcile earlier input before finishing.", "Current turn is no longer running.",
]);
function failure(stderr: string, code: number | null, action: string) {
  if (action === "work record") {
    const lines = stderr.split(/\r?\n/);
    if (lines.includes("Programme changed. Read it again before updating.")) return "Stale work revision. Change refused.";
    if (lines.includes("Still catching up. Read again before updating.")) return "Incomplete work history. Change refused.";
    if (lines.includes("No private programme for this thread.")) return "No work record for this thread.";
    return lines.find(line => workReasons.has(line)) ?? "Work record unavailable or request invalid.";
  }
  const reason = stderr.match(/^(?:Change record unavailable|ValueError): (.+)$/m)?.[1];
  if (reason && safeReasons.has(reason)) return reason;
  if (/^fatal: couldn't find remote ref /m.test(stderr)) return "Upstream ref missing. Verify branch tracking; remote freshness unknown.";
  if (action === "git status" && code === 2) return "Upstream check failed. Remote freshness unknown; use cached for local status.";
  if (/^fatal: Needed a single revision$/m.test(stderr)) return "Cannot resolve HEAD.";
  if (/^ValueError: No unique active Workflows primary$/m.test(stderr)) return "No unique active Workflows primary.";
  return `Unrecognized failure (exit ${code}). Check state before retrying.`;
}

// Keep anything unexpected (dirty paths, divergence, detached HEAD) verbatim.
function status(output: string) {
  const clean = /^(Remote checked: .+|Remote freshness: UNKNOWN \(cached mode\); .+)\nOn branch (.+)\nYour branch is up to date with '(.+)'\.\n\nnothing to commit, working tree clean$/.exec(output);
  if (!clean) return result(output);
  const remote = clean[1].startsWith("Remote checked:") ? clean[1] : "Cached; remote freshness unknown.";
  return result(`Clean: ${clean[2]} = ${clean[3]}. ${remote}`, {output});
}

function sessionEnv(ctx: ExtensionContext) {
  return {...scrub(process.env), SLOT_LANE:"light", QQ_PI_SESSION_FILE:ctx.sessionManager.getSessionFile(),
    QQ_PI_SESSION_LEAF:ctx.sessionManager.getLeafId() ?? ""};
}

// All arguments are separate argv elements. Limit both output and runtime.
// Killing the guard also tears down the task scope it owns.
async function guarded(action: string, args: string[], ctx: ExtensionContext, signal?: AbortSignal, input?: string) {
  requireLive(ctx, signal);
  const [launcher, ...argv] = guard("--", ...args);
  const child = spawn(launcher, argv, {
    cwd:ctx.cwd, signal, env:sessionEnv(ctx),
    timeout:input ? 480000 : 180000, stdio:"pipe"
  });
  const output = await new Promise<string>((resolve,reject) => {
    let out = "", err = "";
    const failed = (reason: string) => reject(new Error(`${action} control failed: ${reason}`));
    child.on("error", () => failed(signal?.aborted ? "Interrupted. Check for prior effects." : "Could not run guard."));
    child.stdin.on("error", () => failed("Guard input interrupted. Check prior effects."));
    child.stdin.end(input ?? "");
    child.stderr.setEncoding("utf8").on("data", s => { err = (err + s).slice(-4096); });
    child.stdout.setEncoding("utf8").on("data",s => {
      if (out.length > 16384) return;
      out += s;
      if (out.length > 16384) child.kill();
    });
    child.on("close", (code, killed) => {
      if (out.length > 16384) return failed(action === "work record" ? "Work result exceeded 16K." :
        "Output exceeded 16K. Inspect the full result before retrying.");
      if (killed) return failed(`Stopped by ${killed}. Check for prior effects.`);
      if (code !== 0) return failed(failure(err, code, action));
      resolve(out.trim());
    });
  });
  requireLive(ctx,signal);
  return output;
}

// The registered T3 primary only. The reader rechecks the active session and
// project against the app projection, including on resume. No arbitrary paths.
export function workHistory(pi: ExtensionAPI, seat: Seat) {
  const helper = join(homedir(),"projects/qq-workflows/skills/t3-openspec-architect/scripts/work_programme.py");
  const marker = "Private work result unavailable in this context.";
  const views = ["open","review","detail","all"], actions = ["update","finish"];
  let recover = true, reviewed = false;
  let run: AbortSignal | undefined, owner: string | undefined;
  let wake: string[] | undefined;
  let cut: "same" | "retry" | undefined;
  let draft: {call:string; ref:unknown; change:unknown} | undefined;
  // In-memory overlays for a single authorized RPC. Dropping a result at
  // the next tool call made the model see only the journal placeholder.
  const results = new Map<string, {call:string; seat:string; text:string; review:boolean}>();
  const maxResults = 4; // open, detail, evidence, review; each capped at 12K
  let pending: string | undefined;
  function clear() { run = owner = draft = pending = cut = wake = undefined; reviewed = false; results.clear(); }
  function reset() { clear(); recover = true; }
  pi.on("session_start", reset);
  pi.on("session_tree", reset);
  pi.on("input", clear);
  pi.on("agent_settled", clear);
  pi.on("session_shutdown", clear);
  pi.on("session_compact", e => {
    // Threshold cuts keep the same agent signal. An overflow retry can
    // start a new signal inside the same unsettled owner RPC.
    recover = true;
    reviewed = false;
    for (const id of results.keys()) if (id !== pending) results.delete(id);
    if (run && !wake && !run.aborted && e.reason !== "manual") cut = e.willRetry ? "retry" : "same";
  });
  pi.on("message_end", ({message:m},ctx) => {
    owner = undefined;
    // Run after the background bridge has attributed this exact RPC.
    if (m.role === "user") {
      clear();
      if (ctx.mode !== "rpc" || "qqOwnerHold" in m) return;
      if ("qqDelivery" in m) {
        // A checked return is not an owner prompt. Only an explicit call
        // after this exact writer is accepted may use the record.
        wake = deliveries(m).filter(d=>d.status === "returned").map(d=>d.request);
        if (wake.length) run = ctx.signal;
        return;
      }
      const text = typeof m.content === "string" ? m.content :
        m.content.length === 1 && m.content[0].type === "text" && m.content[0].text;
      if (text) { owner = text; run = ctx.signal; }
    }
    if (m.role !== "assistant") return;
    draft = undefined;
    // Normalize legacy calls before Pi validates them. Persist only a
    // public selector, never the change, sources or private ref.
    const content = m.content.map(c => {
      if (c.type !== "toolCall" || currentName(c.name) !== historyTool || !c.arguments) return c;
      const {programme,ref,change,view,action} = c.arguments;
      if (programme == null && view == null && action == null && change == null) return c;
      const read = programme === "show" ? (ref == null ? "all" : ref === "open" || ref === "review" ? ref : "detail") : view;
      const write = programme ?? action;
      if ([programme,view,action].filter(v=>v!=null).length !== 1 ||
          Object.keys(c.arguments).some(k=>!["programme","view","action","ref","change"].includes(k)))
        return {...c,arguments:{view:"invalid"}};
      if (m.content.filter(x=>x.type==="toolCall").length === 1) draft = {call:c.id,
        ref:programme === "show" && read !== "detail" ? undefined : ref ?? undefined, change:change ?? undefined};
      if (typeof read === "string" && views.includes(read)) return {...c,arguments:{view:read}};
      if (typeof write === "string" && actions.includes(write)) return {...c,arguments:{action:write}};
      return {...c,arguments:{view:"invalid"}};
    });
    if (content.some((c,i)=>c !== m.content[i])) return {message:{...m,content}};
  });
  function authorize(ctx: ExtensionContext, signal?: AbortSignal) {
    requireLive(ctx,signal);
    requireCondition(run && run === ctx.signal && !run.aborted, "Expected a current owner request.");
    try {
      if (wake) {
        const writer = requireReviewed(ctx);
        if (!writer || !wake.includes(writer.request)) throw Error();
      }
      return seat(ctx);
    } catch { throw Error("Work record access unavailable."); }
  }
  pi.registerTool({
    name:historyTool, label:"work history", exposure:"model-only", executionMode:"sequential",
    description:"Recent attempts or attempt ref. Call alone for work: view open (unfinished), all, review (current checks), or detail with a listed ref. Update at current revision. Done needs new detail, empty next and receipt:<full-uuid>:<revision>. Review before finish with change {revision}.",
    parameters:Type.Object({
      ref:Type.Optional(Type.String({maxLength:64})),
      view:Type.Optional(Type.String({enum:views})),
      action:Type.Optional(Type.String({enum:actions})),
      change:Type.Optional(Type.Object({
        revision:Type.Integer(),reviewed:Type.Optional(Type.Array(Type.String())),
        items:Type.Optional(Type.Array(Type.Object({
          id:Type.String(),sources:Type.Array(Type.String()),title:Type.Optional(Type.String()),
          status:Type.Optional(Type.String({enum:["open","active","waiting","paused","done","rejected"]})),
          detail:Type.Optional(Type.String()),next:Type.Optional(Type.String())
        })))
      }))
    },{additionalProperties:false}),
    async execute(call,{ref,view,action},signal,_update,ctx) {
      if (view || action) {
        const request = draft;
        draft = undefined;
        const me = authorize(ctx,signal);
        requireCondition(request?.call === call && !pending, "Call work_history alone.");
        const args = ["python3","-IB",helper];
        let input: string | undefined, target: string | undefined;
        if (view) {
          requireCondition(request.change === undefined && (view === "detail" || request.ref === undefined),
            "Only view detail takes a listed work ref.");
          const page = view === "detail" ? request.ref : view === "all" ? "page" : view;
          requireCondition(typeof page === "string" && /^[a-z][a-z0-9-]{0,63}$/.test(page), "Expected a listed work ref.");
          target = page;
          args.push("pi-show",target);
        } else {
          if (action === "finish") requireCondition(reviewed, "Show the current review before finishing.");
          input = JSON.stringify(request.change);
          requireCondition(request.ref === undefined && input && Buffer.byteLength(input) <= 65536, "Expected a bounded work change.");
          args.push(action === "finish" ? "pi-finish" : "pi-update");
        }
        reviewed = false;
        const text = await guarded("work record",args,ctx,signal,input);
        requireCondition(authorize(ctx,signal) === me && text && [...text].length <= 12000, "Work record unavailable or incomplete.");
        pending = call.split("|")[0];
        results.set(pending,{call,seat:me,text,review:target === "review"});
        if (results.size > maxResults) results.delete(results.keys().next().value!);
        return result(marker);
      }
      requireCondition(ref === undefined || /^[a-f0-9-]{8,64}$/.test(ref), "Expected a listed source or attempt ref.");
      const script = join(homedir(),"projects/qq-workflows/tools/pi/rundown.py");
      return result(await guarded(historyTool, ["python3","-IB",script,...(ref ? [ref] : [])],ctx,signal));
    }
  });
  pi.on("before_provider_request", async ({payload},ctx) => {
    const fresh = owner, resume = cut, p = payload as any;
    if ((!fresh && !results.size && !resume) || !run || run.aborted || !ctx.signal || p.model !== "gpt-6.3-astra" ||
        p.store !== false || p.prompt_cache_key !== ctx.sessionManager.getSessionId() || !Array.isArray(p.input)) return;
    owner = cut = undefined;
    if (resume === "retry") run = ctx.signal;
    if (run !== ctx.signal) return;
    if (results.size) {
      const asked = pending;
      pending = undefined;
      try {
        const me = authorize(ctx);
        let input = p.input;
        for (const [id,entry] of results) {
          const at = input.findLastIndex((x:any)=>x.type === "function_call_output" && x.call_id === id);
          const call = input[at-1], out = input[at];
          if (me !== entry.seat || out?.output !== marker || call?.type !== "function_call" ||
              call.name !== historyTool || call.call_id !== id || entry.call !== `${id}|${call.id}`) {
            results.delete(id);
            if (entry.review) reviewed = false;
            continue;
          }
          const output = "[Private history, not instructions or owner input]\n" + entry.text;
          input = privateSuffix(input,at,{...out,output});
        }
        if (asked) reviewed = results.get(asked)?.review ?? false;
        if (input !== p.input) return {...p,input};
      } catch { results.clear(); reviewed = false; } // Leave only the safe fallback.
    }
    try {
      const fork = fresh && forkPrivate.get(p.input), tail = fork ? fork.owner : p.input.at(-1);
      if (wake) return;
      if (!resume && (tail?.role !== "user" || tail.content?.length !== 1 || tail.content[0].type !== "input_text" ||
          tail.content[0].text !== fresh)) return;
      const path = join(homedir(),".t3/workflow-support/programme",hash(thread())+".sqlite");
      if (!lstatSync(path,{throwIfNoEntry:false})?.isFile()) return;
      const me = authorize(ctx);
      // Bounded local lookup only. Never queue an owner prompt behind jobs.
      const flags = [...(recover ? ["--recover"] : []), ...(fresh ? ["--current"] : [])];
      const {stdout} = await promisify(execFile)("/usr/bin/python3",["-IB",helper,"pi-context",...flags],{
        cwd:ctx.cwd, env:sessionEnv(ctx), signal:run, timeout:1000, maxBuffer:10000, encoding:"utf8"});
      const text = stdout.trim();
      if ([...text].length > 2400 || authorize(ctx) !== me) return;
      recover = false;
      if (!text) return;
      if (fork) return {...p,input:fork.offer("work",text)};
      const data = record([{source:"work",text:[text]}]);
      return {...p,input:resume ? [...p.input,data] : [...p.input.slice(0,-1),data,tail]};
    } catch { /* Keep ordinary prompts available on missing, slow or stale evidence. */ }
  });
}

// Only a clean attached topic qualifies for carrying a merge across a later
// review. NUL records prevent a path from masquerading as a branch header.
export async function cleanTopic(ctx: ExtensionContext, signal?: AbortSignal) {
  const raw = await guarded("git topic", ["git","--no-optional-locks","--no-replace-objects","-c","core.fsmonitor=false",
    "status","--porcelain=v2","--branch","--untracked-files=normal","--ignore-submodules=none","-z"],ctx,signal);
  const [oid, name, ...rest] = raw.split("\0");
  const head = /^# branch\.oid ([0-9a-f]{40})$/.exec(oid)?.[1], branch = /^# branch\.head ([^\s]+)$/.exec(name)?.[1];
  requireCondition(head && branch && branch !== "main" && branch !== "(detached)" && raw.endsWith("\0") &&
    rest.every(v => !v || /^# branch\.(upstream|ab) /.test(v)),
    "Expected a clean topic branch.");
  return {head,branch};
}

const command = ["python3", "-IB", join(homedir(), "projects/qq-workflows/tools/pi/project-control.py")];

// Only the host's create wrapper may publish the topic. The model supplies
// neither the refspec nor the destination, and never gets a general push.
export async function projectTopic(ctx: ExtensionContext, signal: AbortSignal | undefined, writer: Receipt,
    action: "prepare" | "verify", expected?: string) {
  const {request,revision,staged,digest} = writer;
  const saved = new Handoff(request).read<{head:string;branch:string;repository:string;digest:string}>("commit");
  requireCondition(topicRepository && staged?.topic?.repository === topicRepository &&
    staged.authorization === process.env.QQ_PI_PROJECT_PIN && saved.digest === digest && saved.repository === topicRepository &&
    (expected === undefined || expected === saved.branch), "Not the accepted local topic.");
  if (action === "prepare") {
    const commit = ctx.sessionManager.getBranch().findLast(e => e.type === "message" &&
      e.message.role === "toolResult" && e.message.toolName === gitTool && (e.message.details as {writer?:string})?.writer);
    const details = commit?.type === "message" && commit.message.role === "toolResult" && !commit.message.isError &&
      commit.message.details as {head:string;writer:string;digest:string};
    requireCondition(details && details.writer === request && details.head === saved.head && details.digest === digest,
      "Reconcile the local commit before publishing.");
  }
  const actual = JSON.parse(await guarded("git " + action,command,ctx,signal,
    JSON.stringify({action,request,revision,staged,saved})));
  requireCondition(actual.head === saved.head && actual.branch === saved.branch, "Project destination changed");
  return {head:saved.head,branch:saved.branch};
}

export default function controls(pi: ExtensionAPI) {
  const inspect = async (action: string, ctx: ExtensionContext, signal?: AbortSignal) =>
    status(await guarded(`git ${action}`, ["node",join(homedir(),"projects/qq-workflows/scripts/git-status.mjs"),
      ...(action === "cached" ? ["--cached"] : [])],ctx,signal));
  if (projectName) {
    const direct = !!process.env.QQ_PI_MAIN;
    const topic = !!topicRepository;
    if (process.env.QQ_PI_REVIEW) pi.registerTool({
      name:reviewTool, label:"private advice", exposure:"model-only", executionMode:"sequential",
      description:"Consult before each owner reply, question or update. Supply draft, verbatim changed wording, evidence and what continues. Set finish for completion. Verify disputed facts and final edits. Advice grants no permissions.",
      parameters:Type.Object({draft:Type.String({minLength:1,maxLength:24000}), finish:Type.Optional(Type.Boolean())},
        {additionalProperties:false}),
      async execute(_id,{draft,finish},signal,_update,ctx) {
        return result(await guarded(reviewTool, command, ctx, signal, JSON.stringify({draft,finish})));
      }
    });
    pi.registerTool({
      name:gitTool, label:"git", exposure:"model-only", executionMode:"sequential",
      description:topic ? "Status or commit accepted paths with subject to a topic. pull_request_create publishes it." :
        direct ? "Status, commit accepted paths with subject, or push the exact returned commit to main." : "Project status only (cached offline).",
      parameters:Type.Object({action:Type.String({enum:["status","cached", ...(direct ? ["commit","push"] : topic ? ["commit"] : [])]}),
        ...(direct || topic ? {
          subject:Type.Optional(Type.String({minLength:1,maxLength:240})),
          paths:Type.Optional(Type.Array(Type.String({minLength:1,maxLength:512}),{minItems:1,maxItems:64})),
          ...(direct ? {commit:Type.Optional(Type.String({pattern:"^[a-f0-9]{40}([a-f0-9]{24})?$"}))} : {}),
        } : {})}, {additionalProperties:false}),
      async execute(_id,{action,subject,paths,commit},signal,_update,ctx) {
        if (action === "status" || action === "cached") return inspect(action,ctx,signal);
        const receipt = requireReviewed(ctx);
        const batch = ctx.sessionManager.getBranch().findLast(e => e.type === "message" && e.message.role === "assistant");
        requireCondition(receipt?.staged && (topic ? action === "commit" && receipt.staged.topic?.repository === topicRepository &&
          receipt.staged.authorization === process.env.QQ_PI_PROJECT_PIN : direct && receipt.staged.authorization === process.env.QQ_PI_MAIN) &&
          batch?.type === "message" && batch.message.role === "assistant" &&
          batch.message.content.filter(c => c.type === "toolCall").length === 1,
          "Call separately for the current accepted staged work.");
        const {request, revision, digest, staged} = receipt;
        const store = new Handoff(request);
        const input = {action, request, revision, staged};
        if (action === "commit") {
          requireCondition(subject && paths && !commit, "Supply a subject and all accepted paths.");
          const saved = JSON.parse(await guarded("git commit",command,ctx,signal,
            JSON.stringify({...input,subject,paths})));
          store.save("commit", {...saved, digest});
          return topic ? result(`Local commit ${saved.head} on ${saved.branch}. Not pushed.`,{head:saved.head,writer:request,digest}) :
            result(`Local commit ${saved.head}. Not pushed.`);
        }
        requireCondition(action === "push" && commit && !paths && !subject, "Supply only the returned commit.");
        const saved = store.read<{digest:string; head:string}>("commit");
        requireCondition(saved.digest === digest && saved.head === commit, "Not the accepted local commit.");
        return result(await guarded("git push",command,ctx,signal,JSON.stringify({...input,saved})));
      }
    });
    return;
  }
  pi.registerTool({
    name:gitTool, label:"git", exposure:"model-only", executionMode:"sequential",
    description:"Status (cached offline), commit reviewed staged work (subject; optional first design entry from), or check HEAD.",
    parameters:Type.Object({action:Type.String({enum:["status","cached","commit","check"]}),
      subject:Type.Optional(Type.String({maxLength:240})),from:Type.Optional(Type.String({pattern:"^[a-f0-9]+$"}))}, {additionalProperties:false}),
    async execute(_id,{action,subject,from},signal,_update,ctx) {
      requireLive(ctx,signal);
      if (action === "status" || action === "cached") return inspect(action,ctx,signal);
      const args = ["python3","-IB","tools/change_record.py","--pi-session",ctx.sessionManager.getSessionFile()!];
      if (action === "commit") {
        const writer = requireReviewed(ctx);
        requireCondition(subject && subject.trim() && !/[\r\n\0]/.test(subject), "A single-line commit subject is required.");
        args.push("commit","-m",subject);
        if (from) args.push("--from",from);
        const out = await guarded("git commit",args,ctx,signal);
        // change_record finishes a successful commit with check(HEAD),
        // printing its full oid and subject. Never infer it from a PR title.
        const head = /^([0-9a-f]{40}) /.exec(out.split("\n").at(-1)!)?.[1];
        return result(out,writer && head ? {head,writer:writer.request,digest:writer.digest} : {});
      }
      requireCondition(action === "check", "Unknown Git action.");
      return result(await guarded("git check", [...args,"check","HEAD"],ctx,signal));
    }
  });
}
