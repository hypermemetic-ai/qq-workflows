// Parent-only operations. No free-form shell, executable, ref, path or service arguments.
import { spawn } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { pending, requireReviewed, stopped } from "./background.ts";
import { guard, scrub, trustedWorkspace } from "./execution.ts";

const goalKey = "qq.goal", finishKey = "qq.finish", reminderKey = "qq.continue";
const option = (...names: string[]) => Type.Union(names.map(n => Type.Literal(n)));
const result = (text: string) => ({content: [{type:"text" as const, text}], details:{}});
function requireCondition(ok: unknown, message: string): asserts ok {
  if (!ok) throw new Error(message);
}

function current(ctx: ExtensionContext) {
  const branch = ctx.sessionManager.getBranch();
  const latest = (name: string) => {
    const e = branch.findLast(e => e.type === "custom" && e.customType === name);
    return e?.type === "custom" ? {id:e.id, data:e.data as any} : undefined;
  };
  const at = branch.findLastIndex(e => e.type === "message" && e.message.role === "user" && !("qqDelivery" in e.message));
  const owner = branch[at]?.id;
  const work = latest("qq.execution");
  const delivery = branch.slice(at+1).findLast(e => e.type === "message" && e.message.role === "toolResult" &&
    (e.message.toolName === "execute_outcome" || e.message.toolName === "control_outcome"));
  const result = delivery?.type === "message" && delivery.message.role === "toolResult" ? delivery.message : undefined;
  const details = result?.details as {request?:string;digest?:string} | undefined;
  const checked = work?.data?.status === "returned" && result && !result.isError &&
    (work.data.request ? work.data.acceptedOwner === owner && result.toolName === "control_outcome" &&
      details?.request === work.data.request && details?.digest === work.data.digest :
      work.data.owner === owner && result.toolName === "execute_outcome" && result.toolCallId === work.data.call);
  return { goal:latest(goalKey), owner, finish:latest(finishKey)?.data,
    last:latest(reminderKey)?.data, work:checked ? work?.id : undefined };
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
    name:"qq_goal", label:"Objective", exposure:"model-only", executionMode:"sequential",
    description:"Read or set the owner's ongoing objective. State active needs objective and next open test. Use blocked with the reason for holds, pending choices and blockers. Done needs evidence and an accepted finish review.",
    parameters:Type.Object({
      state:option("read","active","blocked","done"),
      objective:Type.Optional(Type.String({maxLength:1500})),
      next:Type.Optional(Type.String({maxLength:900})),
      evidence:Type.Optional(Type.String({maxLength:1500})),
    }),
    async execute(_id,p,signal,_update,ctx) {
      requireLive(ctx,signal);
      const {owner,goal,finish,work} = current(ctx);
      if (p.state === "read") return result(JSON.stringify(goal?.data ?? null));
      const objective = p.objective?.trim() || goal?.data?.objective;
      const next = p.next?.trim(), evidence = p.evidence?.trim();
      requireCondition(owner && objective, "Give the owner's objective.");
      if (p.state === "done") {
        requireReviewed(ctx);
        requireCondition(evidence && !next && goal?.data?.state === "active" && goal.data.owner === owner &&
          objective === goal.data.objective && work && finish?.goal === goal.id && finish.work === work,
          "Completion needs a current checked outcome, finish review and evidence.");
      } else requireCondition(next, "Give the next test or the reason for waiting.");
      const data = {state:p.state,objective,next,evidence,owner};
      pi.appendEntry(goalKey,data);
      return result(JSON.stringify(data));
    }
  });

  pi.registerTool({
    name:"qq_advisor", label:"Astra review", exposure:"model-only", executionMode:"sequential",
    description:"Privately consult on direction, advise on the outgoing draft, or review a proposed finish. Include the evidence and outstanding work.",
    parameters:Type.Object({mode:option("consult","advise","finish"), draft:Type.String({minLength:1,maxLength:24000})}),
    async execute(_id,{mode,draft},signal,_update,ctx) {
      requireLive(ctx, signal);
      const {goal,work,owner} = current(ctx);
      // Even a failed second finish consultation invalidates an earlier pass.
      if (mode === "finish") pi.appendEntry(finishKey,{});
      const path = join(homedir(),".t3/claude-architect/.claude/skills/t3-openspec-architect/scripts/astra_reply.py");
      const flags = mode === "advise" ? [] : ["--" + mode];
      const body = goal ? draft + "\n\nCurrent Pi objective\n" + JSON.stringify(goal.data) : draft;
      const answer = await guarded(["python3","-I",path,"--advise",...flags],ctx,signal,body);
      const advice = JSON.parse(answer);
      if (mode === "finish") {
        const accepted = advice.ready && !advice.owner_wrote_while_this_was_written &&
          goal?.data?.state === "active" && goal.data.owner === owner && work;
        if (accepted) pi.appendEntry(finishKey,{goal:goal!.id,work});
      }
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

  function hold(ctx: ExtensionContext) {
    const {goal} = current(ctx);
    if (goal?.data?.state === "active") {
      pi.appendEntry(goalKey,{...goal.data,state:"blocked",
        next:"Stopped or interrupted. Check earlier effects and close any stopped task. Do not resume without owner direction."});
    }
  }
  pi.on("agent_settled", (event,ctx) => {
    if (event.aborted) hold(ctx);
  });

  // Recover from the selected branch, including after compaction. A new user
  // message must be reconciled before it can authorize another continuation.
  pi.on("before_agent_start", (event,ctx) => {
    if (stopped(ctx)) hold(ctx);
    const {goal} = current(ctx);
    if (goal?.data?.state === "active" || goal?.data?.state === "blocked") {
      return {systemPrompt:event.systemPrompt + "\nPrior objective (reconcile newer input first)\n" + JSON.stringify(goal.data)};
    }
  });
  pi.on("agent_before_settle", (event,ctx) => {
    if (pending(ctx) || event.outcome !== "completed" || event.context.pendingMessages.length ||
        event.continue || ctx.hasPendingMessages() || ctx.signal?.aborted || !trustedWorkspace(ctx.cwd)) return;
    const {owner,goal,work,last} = current(ctx);
    const g = goal?.data;
    if (!owner || g?.state !== "active" || g.owner !== owner || !g.next || !g.objective) return;
    // One reminder without progress. A second requires a different checked
    // outcome and a changed next test. Never wake an idle process.
    if (last?.owner === owner && (!work || work === last.work || g.next === last.next)) return;
    return {continue:true, entries:[...event.entries,
      {type:"custom" as const, customType:reminderKey, data:{owner,work,next:g.next}},
      {type:"custom_message" as const,customType:reminderKey,display:false,
        content:"Your objective remains open. Continue the authorized work or record the actual blocker. Next test: " + g.next}
    ]};
  });
}
