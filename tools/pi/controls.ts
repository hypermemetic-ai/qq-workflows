// Parent-only operations. No free-form shell, executable, ref, path or service arguments.
import { spawn } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { requireReviewed } from "./background.ts";
import { guard, scrub, trustedWorkspace } from "./execution.ts";

const option = (...names: string[]) => Type.Union(names.map(n => Type.Literal(n)));
const result = (text: string) => ({content: [{type:"text" as const, text}], details:{}});
function requireCondition(ok: unknown, message: string): asserts ok {
  if (!ok) throw new Error(message);
}

function requireLive(ctx: ExtensionContext, signal?: AbortSignal) {
  requireCondition(trustedWorkspace(ctx.cwd) && ctx.sessionManager.getSessionFile() &&
    !ctx.hasPendingMessages() && !signal?.aborted, "A current, authorized Workflows session is required.");
}

// All arguments are separate argv elements. Limit both output and runtime.
// Killing the guard also tears down the task scope it owns.
async function guarded(args: string[], ctx: ExtensionContext, signal?: AbortSignal, draft = "") {
  requireLive(ctx, signal);
  const [launcher, ...argv] = guard("--", ...args);
  const child = spawn(launcher, argv, {
    cwd:ctx.cwd, signal,
    env:{...scrub(process.env),
      SLOT_LANE:"light",QQ_PI_SESSION_FILE:ctx.sessionManager.getSessionFile(),
      QQ_PI_SESSION_LEAF:ctx.sessionManager.getLeafId() ?? ""},
    timeout:180000, stdio:["pipe","pipe","ignore"]
  });
  const output = await new Promise<string>((resolve,reject) => {
    let out = "";
    const failed = () => reject(new Error("Guarded " + args.at(0) + " control failed. Check authority and state before retrying."));
    child.on("error",failed);
    child.stdin.on("error",failed);
    child.stdout.setEncoding("utf8").on("data",s => {
      if (out.length > 16384) return;
      out += s;
      if (out.length > 16384) child.kill();
    });
    child.on("close",code => code === 0 && out.length <= 16384 ? resolve(out.trim()) : failed());
    child.stdin.end(draft);
  });
  requireLive(ctx,signal);
  return output;
}

export default function controls(pi: ExtensionAPI) {
  pi.registerTool({
    name:"qq_advisor", label:"Astra review", exposure:"model-only", executionMode:"sequential",
    description:"Privately consult on direction, advise on the outgoing draft, or review a proposed finish. Include the evidence and outstanding work.",
    parameters:Type.Object({mode:option("consult","advise","finish"), draft:Type.String({minLength:1,maxLength:24000})}),
    async execute(_id,{mode,draft},signal,_update,ctx) {
      requireLive(ctx, signal);
      const path = join(homedir(),".t3/claude-architect/.claude/skills/t3-openspec-architect/scripts/astra_reply.py");
      const flags = mode === "advise" ? [] : ["--" + mode];
      const answer = await guarded(["python3","-I",path,"--advise",...flags],ctx,signal,draft);
      JSON.parse(answer);
      return result(answer);
    }
  });

  pi.registerTool({
    name:"qq_record", label:"Git receipt", exposure:"model-only", executionMode:"sequential",
    description:"Check Git status (cached for offline), record and commit staged work with a subject and optional first design entry, or check HEAD.",
    parameters:Type.Object({action:option("status","cached","commit","check"),
      subject:Type.Optional(Type.String({maxLength:240})),from:Type.Optional(Type.String({pattern:"^[a-f0-9]+$"}))}),
    async execute(_id,{action,subject,from},signal,_update,ctx) {
      requireLive(ctx,signal);
      if (action === "status" || action === "cached") {
        return result(await guarded(["node",join(homedir(),"projects/qq-workflows/scripts/git-status.mjs"),
          ...(action === "cached" ? ["--cached"] : [])],ctx,signal));
      }
      const args = ["python3","-IB","tools/change_record.py","--pi-session",ctx.sessionManager.getSessionFile()!];
      if (action === "commit") {
        requireReviewed(ctx);
        requireCondition(subject && subject.trim() && !/[\r\n\0]/.test(subject), "A single-line commit subject is required.");
        args.push("commit","-m",subject);
        if (from) args.push("--from",from);
      } else args.push("check","HEAD");
      return result(await guarded(args,ctx,signal));
    }
  });
}
