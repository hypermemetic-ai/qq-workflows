import { isDeepStrictEqual } from "node:util";
import type { ExtensionAPI, ExtensionContext, ExtensionToolContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { ignoreRetiredReminders, legacyOperation, operation, project, report, standardPayload } from "./execution.ts";
import {
  Handoff,
  hash,
  traceHash,
  instance,
  model,
  projection,
  requireOk,
  route,
  taskKey,
  thread,
  type Correction,
  type Grant,
  type Receipt,
  type Snapshot,
} from "./handoff.ts";
import { destination } from "./report.ts";

const prefix = "mcp__t3-code__";
export const internal = ["orchestrator_capabilities", "delegate_task", "task_cancel", "t3_thread_send"].map(
  (n) => prefix + n,
);
const control = "control_outcome";
const isDispatch = (name: string) => name === operation || name === legacyOperation || name === report;
const isExecutionControl = (name: string) => isDispatch(name) || name === control;
const text = (text: string) => ({ type: "text" as const, text });
const reply = (body: string, details: unknown) => ({ content: [text(body)], details });

// Never derive display text by truncating the private brief or transcript.
function displayLine(value: string, brief: string) {
  const line = value.trim();
  if (/[\p{Cc}\p{Zl}\p{Zp}]|QQ-(?:EXEC|STEER):|```|Bearer\s|-----BEGIN |\b(?:sk-|ghp_)\S{12}/iu.test(value)) return;
  if (line && !line.includes(brief.trim())) return line;
}

// One writer at a time. Reconstruct only from successful calls on this branch.
export function pending(ctx: ExtensionContext) {
  const row = ctx.sessionManager
    .getBranch()
    .findLast(
      (e) =>
        e.type === "message" &&
        e.message.role === "toolResult" &&
        !e.message.isError &&
        (isDispatch(e.message.toolName) ||
          (e.message.toolName === control && (e.message.details as { status?: string })?.status !== "steered")),
    );
  if (
    row?.type === "message" &&
    row.message.role === "toolResult" &&
    (row.message.details as { status?: string })?.status === "dispatched"
  ) {
    return row.message.details as Grant;
  }
}
function stable(ctx: ExtensionContext, signal?: AbortSignal) {
  requireOk(!signal?.aborted && !ctx.signal?.aborted && !ctx.hasPendingMessages(), "Reconcile queued input first.");
  return route(ctx);
}
function bound(ctx: ExtensionContext, grant: Grant) {
  requireOk(
    grant.parent === ctx.sessionManager.getSessionId() &&
      grant.parentFile === ctx.sessionManager.getSessionFile() &&
      grant.thread === thread(),
  );
  const entries = ctx.sessionManager.getBranch();
  const at = entries.findIndex((e) => e.id === grant.callEntry);
  requireOk(at >= 0 && !entries.slice(at + 1).some((e) => e.type === "context_edit"));
  const store = new Handoff(grant.request);
  requireOk(isDeepStrictEqual(store.read("grant"), grant));
  return store;
}
// Neither an idle Stop nor interruption of a queued delivery necessarily
// sends an abort to the parent Pi process. Reconcile on the next turn.
function revokeIfStopped(ctx: ExtensionContext, grant: Grant) {
  try {
    if (projection(grant).stopped) bound(ctx, grant).revoke();
  } catch {
    // Missing authority is a hold, never a reason to restart a job.
  }
}
function completed(ctx: ExtensionContext, grant: Grant, adopting = false) {
  const store = bound(ctx, grant);
  store.current();
  const task = projection(grant);
  requireOk(task.open && task.status === "completed" && task.childStatus === "completed");
  if (adopting) requireOk(!task.queued, "Reconcile queued T3 input before adoption.");
  const revision = store.revision();
  const { receipt, result } = store.read<{ receipt: Receipt; result: string }>("result-" + revision);
  requireOk(
    isDeepStrictEqual({ ...receipt, ...grant, status: "returned" }, receipt) &&
      receipt.status === "returned" &&
      receipt.revision === revision &&
      receipt.childSessionFile === task.childSessionFile &&
      receipt.digest === traceHash(receipt.workerFile) &&
      result.length <= 2400,
  );
  return { receipt, result };
}

// Revalidate before completion or publication, including after a restart.
export function requireReviewed(ctx: ExtensionContext) {
  requireOk(
    !pending(ctx) && !ctx.hasPendingMessages() && !ctx.signal?.aborted,
    "Reconcile outstanding work and input first.",
  );
  const branch = ctx.sessionManager.getBranch();
  const batch = branch.findLast((e) => e.type === "message" && e.message.role === "assistant");
  requireOk(
    batch?.type === "message" &&
      batch.message.role === "assistant" &&
      !batch.message.content.some((c) => c.type === "toolCall" && isExecutionControl(c.name)),
    "Finish execution controls in a separate turn before publication.",
  );
  const last = branch.findLast(
    (e) =>
      e.type === "message" &&
      e.message.role === "toolResult" &&
      isExecutionControl(e.message.toolName),
  );
  requireOk(
    last?.type === "message" && last.message.role === "toolResult" && !last.message.isError,
    "No reviewed execution.",
  );
  const review = last.message.details as Receipt & { acceptedOwner: string; delivery: string };
  requireOk(!review?.inbox, "A workflow report cannot authorize publication.");
  const latest = branch.findLast((e) => e.type === "message" && e.message.role === "user");
  if (isDispatch(last.message.toolName) && !review?.request) {
    // Synchronous SDK route only. No pre-migration result authorizes a new T3 publication.
    requireOk(!process.env.QQ_PI_PROJECT_ID && review?.status === "returned" && review.owner === latest?.id);
    return;
  }
  requireOk(
    !last.message.isError && review?.status === "returned" && latest?.id === review.delivery,
    "No current reviewed execution.",
  );
  const store = new Handoff(review.request);
  const { receipt } = completed(ctx, store.read<Grant>("grant"), true);
  requireOk(isDeepStrictEqual({ ...review, ...receipt }, review));
}

export default function background(pi: ExtensionAPI, primary: readonly string[]) {
  const exposed = [operation, report, control, "qq_record", ...primary];
  const nested = new Map<string, string>();
  let discovered = false,
    launching = false;
  ignoreRetiredReminders(pi);
  pi.on("session_start", () => pi.setActiveTools(exposed));
  // Tool results in a single assistant batch may not be visible to siblings.
  pi.on("turn_end", () => {
    launching = false;
  });
  pi.on("before_provider_request", (e, ctx) => standardPayload(e.payload, ctx.model));
  pi.on("tool_call", (e, ctx) => {
    if ([prefix + "pull_request_create", prefix + "pull_request_merge"].includes(e.toolName)) requireReviewed(ctx);
    const ok = e.parentToolCallId ? nested.get(e.parentToolCallId) === e.toolName : exposed.includes(e.toolName);
    if (!ok) return { block: true, reason: "Use execute, report_issue or control_outcome." };
  });
  async function invoke(
    ctx: ExtensionToolContext,
    call: string,
    name: string,
    args: Record<string, unknown>,
    signal?: AbortSignal,
  ) {
    nested.set(call, prefix + name);
    try {
      const out = await ctx.executeTool(prefix + name, args, { signal });
      const part = out.result.content[0];
      requireOk(!out.isError && part?.type === "text", `T3 ${name} refused. Reconcile before retrying.`);
      return JSON.parse(part.text);
    } catch (error) {
      discovered = false;
      throw error;
    } finally {
      nested.delete(call);
    }
  }
  pi.on("message_end", ({ message: m }, ctx) => {
    if (m.role === "toolResult" && isExecutionControl(m.toolName)) {
      const { nestedCalls, ...compact } = m;
      return { message: compact };
    }
    if (m.role !== "user") return;
    const body =
      typeof m.content === "string" ? m.content : m.content.map((c) => (c.type === "text" ? c.text : "")).join("");
    if (!body.startsWith("Delegated task node:delegated-task:")) return;
    // T3's wake is the only delivery path. Never use its free text or an
    // assistant's claimed task id as proof of a result or a new owner turn.
    let note = "Unverified or stale T3 completion. Do not rely on it; reconcile the task.";
    let delivery: Record<string, unknown> | undefined;
    try {
      const grant = pending(ctx);
      requireOk(grant && body.startsWith(`Delegated task ${grant.taskId} `));
      const state = projection(grant, body);
      // A server restart can deliver the same wake again. Never count the
      // retry as new owner authorization or present the same result twice.
      delivery = {
        request: grant.request,
        taskId: grant.taskId,
        childThreadId: grant.childThreadId,
        status: "ignored",
      };
      requireOk(
        state.open &&
          !ctx.sessionManager
            .getBranch()
            .some((e) => e.type === "message" && (e.message as any).qqDelivery?.request === grant.request),
      );
      delivery = { ...delivery, status: "failed" };
      const status = state.childStatus === "cancelled" ? "interrupted" : state.status;
      note = (grant.inbox ? `Private case issue-${hash(grant.request)}: ` : "") +
        `Execution ${grant.request} ${status} without a verified receipt. This is an automatic notice, not owner input. Reconcile side effects and cancel before retrying.`;
      const { receipt, result } = completed(ctx, grant);
      delivery = {
        ...delivery,
        status: "returned",
        digest: receipt.digest,
        revision: receipt.revision,
      };
      note = `Checked execution ${grant.request}. Automatic delivery, not owner input. Review against intervening input, accept or cancel, then continue any open work. This worker has ended.\n${result}`;
    } catch {
      /* Absent, revoked or altered receipts never carry model output. */
    }
    // In particular, text resembling a wake cannot make owner input invisible.
    return {
      message: { ...m, content: [text(note)], ...(delivery ? { qqDelivery: delivery } : {}) },
    };
  });
  pi.on("before_agent_start", (e, ctx) => {
    const job = pending(ctx);
    if (!job) return;
    revokeIfStopped(ctx, job);
    return {
      systemPrompt:
        e.systemPrompt +
        `\nExecution ${job.request} awaits delivery or review. Answer side questions normally. Use control_outcome to steer a correction, cancel a stop or interrupted job, or review a checked result. Do not poll.`,
    };
  });
  pi.registerTool({
    name: operation,
    label: "Execute",
    exposure: "model-only",
    executionMode: "sequential",
    description:
      "Investigate or implement one checked outcome in the background with this conversation. Include the comparison and limits. T3 delivers the result. Do not poll or wait. End the turn if nothing else needs doing.",
    parameters: Type.Object({
      title: Type.String({ minLength: 1, maxLength: 64, description: "Short, specific T3 title, e.g. Recover qq-relay. No private details." }),
      assignment: Type.String({ minLength: 1, maxLength: 200, description: "First message visible in T3. Summarize the task in one sentence without private details." }),
      outcome: Type.String({ minLength: 1, description: "Full worker instructions, comparison and limits. Not the T3 opening message." }),
    }),
    prepareLoadout: () => ({ hiddenDeclarations: [legacyOperation, "qq_advisor"] }),
    async execute(call, { title, assignment, outcome }, signal, _update, ctx) {
      const heading = displayLine(title, outcome), prompt = displayLine(assignment, outcome);
      requireOk(heading && prompt, "Use a separate, single-line T3 summary without private details.");
      return dispatch(operation, call, outcome, heading, prompt, signal, ctx);
    },
  });
  pi.registerTool({
    name: report,
    label: "Report workflow issue",
    exposure: "model-only",
    executionMode: "sequential",
    description: "Start an inherited background fork to document one observed process failure in the private Workflows inbox. Give a one-sentence description. No repair or publication. T3 delivers the receipt.",
    parameters: Type.Object({ issue: Type.String({ minLength: 1, maxLength: 500 }) }),
    async execute(call, { issue }, signal, _update, ctx) {
      return dispatch(report, call, issue, "Report a workflow issue",
        "Check the evidence and file one private workflow report if supported.", signal, ctx);
    },
  });
  async function dispatch(name: string, call: string, outcome: string, title: string, prompt: string,
                          signal: AbortSignal | undefined, ctx: ExtensionToolContext) {
    const selected = stable(ctx, signal);
    requireOk(!launching && !pending(ctx), "Review or cancel the outstanding execution first.");
    const { refs, history } = project(ctx, call, name);
    const purpose = name === report ? { inbox: destination(selected.project) } : {};
    launching = true;
    const store = new Handoff(undefined, true);
    try {
      if (!discovered) {
        // T3 caps matching models per provider, even when the inherited one would be omitted.
        const cap = await invoke(ctx, call, "orchestrator_capabilities", { search: model }, signal);
        const provider = cap.providers?.find((p: any) => p.providerInstanceId === instance);
        requireOk(
          cap.parentThreadId === thread() &&
            cap.inheritedProviderInstanceId === instance &&
            cap.inheritedModel === model &&
            cap.runtimeMode === "full-access" &&
            cap.features?.cancellation &&
            cap.features.appOwnedSubagents &&
            provider?.driverKind === "pi" &&
            provider.canRunChildTask &&
            provider.models.some(
              (m: any) =>
                m.id === model &&
                m.options?.some((o: any) => o.id === "thinking" && o.values.includes(selected.effort)),
            ),
          "Selected Pi route unavailable for delegation.",
        );
        discovered = true;
      }
      requireOk(!signal?.aborted && isDeepStrictEqual(route(ctx), selected));
      const request = store.id;
      const tag = store.save("snapshot", {
        ...selected,
        ...purpose,
        thread: thread(),
        refs,
        history,
        outcome,
        request,
        system: ctx.getSystemPrompt(),
      } satisfies Snapshot);
      const snapshotHash = hash(tag);
      const task = await invoke(
        ctx,
        call,
        "delegate_task",
        {
          task: prompt,
          clientRequestId: taskKey(request, snapshotHash),
          title,
          mode: "async",
          target: { providerInstanceId: instance, model, options: { thinking: selected.effort } },
        },
        signal,
      );
      const grant: Grant = {
        ...refs,
        ...purpose,
        status: "dispatched",
        effort: selected.effort,
        thread: thread(),
        request,
        prompt,
        presentation: { title, snapshotHash },
        taskId: task.taskId,
        childThreadId: task.childThreadId,
      };
      requireOk(
        task.providerInstanceId === instance &&
          task.model === model &&
          task.childNodeId === grant.taskId &&
          task.options?.some((v: any) => v.id === "thinking" && v.value === selected.effort) &&
          projection(grant).open &&
          !signal?.aborted &&
          isDeepStrictEqual(route(ctx), selected),
      );
      store.save("grant", grant);
      return reply(`Started ${request}. ${task.next}`, grant);
    } catch (error) {
      discovered = false;
      store.revoke();
      throw error;
    }
  }
  pi.registerTool({
    name: control,
    label: "Review work",
    exposure: "model-only",
    executionMode: "sequential",
    description:
      "Steer a running worker only for a correction. After delivery, accept with your review of the result and all newer input in instruction, or cancel. Cancel conflicting work or stop.",
    parameters: Type.Object({
      request: Type.String(),
      action: Type.Union([Type.Literal("steer"), Type.Literal("cancel"), Type.Literal("accept")]),
      instruction: Type.Optional(Type.String({ minLength: 1, maxLength: 4000 })),
      summary: Type.Optional(Type.String({ minLength: 1, maxLength: 180,
        description: "For steer only: concise, T3-visible correction if safe. Omit for private details or reports." })),
    }),
    async execute(call, { request, action, instruction, summary }, signal, _update, ctx) {
      const grant = pending(ctx);
      requireOk(grant && grant.request === request);
      const store = bound(ctx, grant);
      // Revoke before any fallible transport or queued-input check. A steer
      // that lost the race to completion must still invalidate the old result.
      if (action === "cancel") {
        store.revoke();
        stable(ctx, signal);
        const state = projection(grant);
        if (!["completed", "failed", "cancelled", "interrupted"].includes(state.status)) {
          const result = await invoke(ctx, call, "task_cancel", { taskId: grant.taskId }, signal);
          requireOk(result.taskId === grant.taskId);
        }
        return reply("Revoked. Check for earlier side effects.", { status: "cancelled", request });
      }
      store.current();
      const branch = ctx.sessionManager.getBranch();
      const owner = branch.findLast(
        (e) => e.type === "message" && e.message.role === "user" && !("qqDelivery" in e.message),
      );
      if (action === "steer") {
        try {
          stable(ctx, signal);
          const state = projection(grant);
          requireOk(owner && instruction && instruction.trim() && state.open && state.status === "running");
          const revision = store.revision() + 1;
          const detail = grant.inbox ? "Recheck the evidence for this private report."
            : displayLine(summary ?? "", instruction) ?? "Apply the revised instructions and check the result again.";
          const message = grant.presentation && `Correction ${revision}: ${detail}`;
          const tag = store.save("steer-" + revision, { revision, instruction, owner: owner.id, message } satisfies Correction);
          // An already-running old worker still expects its original envelope.
          const sent = await invoke(
            ctx,
            call,
            "t3_thread_send",
            {
              threadId: grant.childThreadId,
              mode: "steer",
              ...(message ? { message, clientRequestId: hash(tag) } : { message: `QQ-STEER:${request}:${revision}:${tag}` }),
            },
            signal,
          );
          requireOk(sent.delivery === "steered" && (!message || (sent.threadId === grant.childThreadId &&
            sent.messageId.endsWith(":thread-send:" + hash(tag)))));
          return reply("Correction queued. Only a new check can return.", {
            status: "steered",
            request,
            revision,
          });
        } catch (error) {
          store.revoke();
          throw error;
        }
      }
      stable(ctx, signal);
      requireOk(owner?.type === "message" && owner.message.role === "user" && instruction?.trim());
      const { receipt } = completed(ctx, grant, true);
      const delivery = branch.findLast((e) => e.type === "message" && e.message.role === "user");
      const marker = delivery?.type === "message" && (delivery.message as any).qqDelivery;
      requireOk(
        delivery &&
          marker?.status === "returned" &&
          marker.request === request &&
          marker.digest === receipt.digest &&
          marker.revision === receipt.revision &&
          marker.taskId === grant.taskId,
        "No current checked delivery. Reconcile first.",
      );
      const ref = {
        ...receipt,
        acceptedOwner: owner.id,
        acceptedPayload: hash(JSON.stringify(owner.message.content)),
        delivery: delivery.id,
      };
      pi.appendEntry("qq.execution", ref);
      return reply("Accepted after review. Trace " + ref.workerFile + "#" + ref.last, ref);
    },
  });
}
