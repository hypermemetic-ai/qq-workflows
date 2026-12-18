// Parent-only operations. No free-form shell, executable, ref, path or service arguments.
import { spawn } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { requireReviewed } from "./background.ts";
import { Handoff } from "./handoff.ts";
import { gitTool, guard, historyTool, projectName, reviewTool, scrub, trustedWorkspace } from "./execution.ts";

const result = (text: string, details = {}) => ({content: [{type:"text" as const, text}], details});
function requireCondition(ok: unknown, message: string): asserts ok {
  if (!ok) throw new Error(message);
}

function requireLive(ctx: ExtensionContext, signal?: AbortSignal) {
  requireCondition(trustedWorkspace(ctx.cwd) && ctx.sessionManager.getSessionFile(), "Expected an authorized Pi session.");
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
  "Project destination changed", "Project base changed", "Accepted staged work changed",
  "Name exactly the accepted paths", "Expected ordinary text files", "Changed blobs exceed 16 MiB",
  "Required project draft check unavailable", "Required draft checks unavailable", "Remote main moved",
  "Direct main delivery not authorized", "Commit already recorded. Use push with that commit",
  "Push unconfirmed. Reconcile before pushing this same commit again", "No registered project lead", "Wrong project lead",
  "Local commit needs reconciliation", "Check remote before retrying", "Project run stopped or replaced",
]);
function failure(stderr: string, code: number | null, status: boolean) {
  const reason = stderr.match(/^(?:Change record unavailable|ValueError): (.+)$/m)?.[1];
  if (reason && safeReasons.has(reason)) return reason;
  if (/^fatal: couldn't find remote ref /m.test(stderr)) return "Upstream ref missing. Verify branch tracking; remote freshness unknown.";
  if (status && code === 2) return "Upstream check failed. Remote freshness unknown; use cached for local status.";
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

// All arguments are separate argv elements. Limit both output and runtime.
// Killing the guard also tears down the task scope it owns.
async function guarded(action: string, args: string[], ctx: ExtensionContext, signal?: AbortSignal, input?: string) {
  requireLive(ctx, signal);
  const [launcher, ...argv] = guard("--", ...args);
  const child = spawn(launcher, argv, {
    cwd:ctx.cwd, signal,
    env:{...scrub(process.env),
      SLOT_LANE:"light",QQ_PI_SESSION_FILE:ctx.sessionManager.getSessionFile(),
      QQ_PI_SESSION_LEAF:ctx.sessionManager.getLeafId() ?? ""},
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
      if (out.length > 16384) return failed("Output exceeded 16K. Inspect the full result before retrying.");
      if (killed) return failed(`Stopped by ${killed}. Check for prior effects.`);
      if (code !== 0) return failed(failure(err, code, action === "git status"));
      resolve(out.trim());
    });
  });
  requireLive(ctx,signal);
  return output;
}

// The registered T3 primary only. The reader rechecks the active session and
// project against the app projection, including on resume. No arbitrary paths.
export function workHistory(pi: ExtensionAPI): string[] {
  if (process.env.QQ_PI_PROJECT_ID !== "f222c9ae-9138-4e9e-aed8-ac655b6ee144" || process.env.QQ_PI_REQUEST ||
      (process.env.T3CODE_HOME || join(homedir(), ".t3")) !== join(homedir(), ".t3")) return [];
  pi.registerTool({
    name:historyTool, label:"work history", exposure:"model-only", executionMode:"sequential",
    description:"Recent cross-session work. Pass a listed ref for sources. Not proof of fulfillment.",
    parameters:Type.Object({ref:Type.Optional(Type.String({pattern:"^[a-f0-9-]{8,64}$"}))}),
    async execute(_id,{ref},signal,_update,ctx) {
      const script = join(homedir(),"projects/qq-workflows/tools/pi/rundown.py");
      return result(await guarded(historyTool, ["python3","-IB",script,...(ref ? [ref] : [])],ctx,signal));
    }
  });
  return [historyTool];
}

export default function controls(pi: ExtensionAPI) {
  const inspect = async (action: string, ctx: ExtensionContext, signal?: AbortSignal) =>
    status(await guarded(`git ${action}`, ["node",join(homedir(),"projects/qq-workflows/scripts/git-status.mjs"),
      ...(action === "cached" ? ["--cached"] : [])],ctx,signal));
  if (projectName) {
    const direct = !!process.env.QQ_PI_MAIN;
    const command = ["python3", "-IB", join(homedir(), "projects/qq-workflows/tools/pi/project-control.py")];
    if (process.env.QQ_PI_REVIEW) pi.registerTool({
      name:reviewTool, label:"private advice", exposure:"model-only", executionMode:"sequential",
      description:"Consult before owner replies. Supply draft, verbatim changed wording, evidence and what continues. You decide.",
      parameters:Type.Object({draft:Type.String({minLength:1,maxLength:24000}), finish:Type.Optional(Type.Boolean())},
        {additionalProperties:false}),
      async execute(_id,{draft,finish},signal,_update,ctx) {
        return result(await guarded(reviewTool, command, ctx, signal, JSON.stringify({draft,finish})));
      }
    });
    pi.registerTool({
      name:gitTool, label:"git", exposure:"model-only", executionMode:"sequential",
      description:direct ? "Status, commit accepted paths with subject, or push the exact returned commit to main." : "Project status only (cached offline).",
      parameters:Type.Object({action:Type.String({enum:["status","cached", ...(direct ? ["commit","push"] : [])]}),
        ...(direct ? {
          subject:Type.Optional(Type.String({minLength:1,maxLength:240})),
          paths:Type.Optional(Type.Array(Type.String({minLength:1,maxLength:512}),{minItems:1,maxItems:64})),
          commit:Type.Optional(Type.String({pattern:"^[a-f0-9]{40}([a-f0-9]{24})?$"})),
        } : {})}, {additionalProperties:false}),
      async execute(_id,{action,subject,paths,commit},signal,_update,ctx) {
        if (action === "status" || action === "cached") return inspect(action,ctx,signal);
        const receipt = requireReviewed(ctx);
        const batch = ctx.sessionManager.getBranch().findLast(e => e.type === "message" && e.message.role === "assistant");
        requireCondition(direct && receipt?.staged && receipt.staged.authorization === process.env.QQ_PI_MAIN &&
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
          return result(`Local commit ${saved.head}. Not pushed.`);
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
        requireReviewed(ctx);
        requireCondition(subject && subject.trim() && !/[\r\n\0]/.test(subject), "A single-line commit subject is required.");
        args.push("commit","-m",subject);
        if (from) args.push("--from",from);
      } else {
        requireCondition(action === "check", "Unknown Git action.");
        args.push("check","HEAD");
      }
      return result(await guarded(`git ${action}`, args,ctx,signal));
    }
  });
}
