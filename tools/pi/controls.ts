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
async function guarded(args: string[], ctx: ExtensionContext, signal?: AbortSignal) {
  requireLive(ctx, signal);
  const [launcher, ...argv] = guard("--", ...args);
  const child = spawn(launcher, argv, {
    cwd:ctx.cwd, signal,
    env:{...scrub(process.env),
      SLOT_LANE:"light",QQ_PI_SESSION_FILE:ctx.sessionManager.getSessionFile(),
      QQ_PI_SESSION_LEAF:ctx.sessionManager.getLeafId() ?? ""},
    timeout:180000, stdio:["ignore","pipe","ignore"]
  });
  const output = await new Promise<string>((resolve,reject) => {
    let out = "";
    const failed = () => reject(new Error("Guarded " + args.at(0) + " control failed. Check authority and state before retrying."));
    child.on("error",failed);
    child.stdout.setEncoding("utf8").on("data",s => {
      if (out.length > 16384) return;
      out += s;
      if (out.length > 16384) child.kill();
    });
    child.on("close",code => code === 0 && out.length <= 16384 ? resolve(out.trim()) : failed());
  });
  requireLive(ctx,signal);
  return output;
}

// The registered T3 primary only. The reader rechecks the active session and
// project against the app projection, including on resume. No arbitrary paths.
export function rundown(pi: ExtensionAPI): string[] {
  if (process.env.QQ_PI_PROJECT_ID !== "f222c9ae-9138-4e9e-aed8-ac655b6ee144" || process.env.QQ_PI_REQUEST ||
      (process.env.T3CODE_HOME || join(homedir(), ".t3")) !== join(homedir(), ".t3")) return [];
  pi.registerTool({
    name:"rundown", label:"Workflows rundown", exposure:"model-only", executionMode:"sequential",
    description:"On demand: recent private Workflows Pi activity across sessions. Pass a listed ref for source IDs. Not proof of fulfillment.",
    parameters:Type.Object({ref:Type.Optional(Type.String({pattern:"^[a-f0-9-]{8,64}$"}))}),
    async execute(_id,{ref},signal,_update,ctx) {
      const script = join(homedir(),"projects/qq-workflows/tools/pi/rundown.py");
      return result(await guarded(["python3","-IB",script,...(ref ? [ref] : [])],ctx,signal));
    }
  });
  return ["rundown"];
}

export default function controls(pi: ExtensionAPI) {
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
