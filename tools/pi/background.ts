import { homedir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { isDeepStrictEqual } from "node:util";
import type { ExtensionAPI, ExtensionContext, ExtensionToolContext, ToolDefinition } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { assignment, displayLine, executeInput, filterRetired, control, currentName, currentOwner, gitTool, operation, project, projectName, report, sharedSeat, type Task } from "./execution.ts";
import {
  Handoff,
  deliveries,
  type Delivery,
  hash,
  traceHash,
  instance,
  model,
  projection,
  projectIndex,
  topicRepository,
  requireOk,
  route,
  snapshotDigest,
  taskKey,
  thread,
  type Correction,
  type Failure,
  type Grant,
  type Receipt,
  type Snapshot,
} from "./handoff.ts";
import { destination } from "./report.ts";
import { audioAllowed, foregroundPayload, readAudio, type CheckedResult } from "./audio.ts";
import { architectFork, type Seat } from "./fork.ts";
import { readerWave } from "./checkpoint.ts";

const prefix = "mcp__t3-code__";
export const internal = ["orchestrator_capabilities", "delegate_task", "task_cancel", "t3_thread_send"].map(
  (n) => prefix + n,
);
const isDispatch = (name: string) => currentName(name) === operation || name === report;
const isExecutionControl = (name: string) => isDispatch(name) || currentName(name) === control;
const text = (text: string) => ({ type: "text" as const, text });
const reply = (body: string, details: unknown) => ({ content: [text(body)], details });
const roles = ["implementation", "review", "research", "design", "test", "general"] as const;
type Execution = Task & { continues?: string; role?: typeof roles[number]; workType?: string };

// RPC omits authorship. While running, the host knows the opener but not
// yet its native turn ID. For an input already on disk at startup (including
// legacy, unmarked restarts), require the exact completed turn binding.
function projectedInputs(ctx: ExtensionContext, previous?: string) {
  const home = process.env.T3CODE_HOME || join(homedir(), ".t3");
  const db = new DatabaseSync(join(home, "userdata/statev2.sqlite"), { readOnly: true });
  try {
    const match = previous ? `r.status='completed' AND m.message_id=json_extract(r.payload_json,'$.userMessageId')
      AND EXISTS (SELECT 1 FROM orchestration_v2_projection_provider_turns v
        WHERE v.run_attempt_id=json_extract(r.payload_json,'$.activeAttemptId')
          AND +v.thread_id=r.thread_id AND v.provider_thread_id=p.provider_thread_id
          AND json_extract(v.payload_json,'$.nativeThreadRef.nativeId')=json_extract(p.payload_json,'$.nativeThreadRef.nativeId')
          AND json_extract(v.payload_json,'$.nativeThreadRef.strength')='strong'
          AND json_extract(v.payload_json,'$.nativeTurnRef.strength')='strong'
          AND json_extract(v.payload_json,'$.nativeTurnRef.nativeId')=?
          AND NOT coalesce(json_extract(v.payload_json,'$.promptDropped'),0))` :
      "r.status='running' AND m.node_id=json_extract(r.payload_json,'$.rootNodeId')";
    return db.prepare(`SELECT m.message_id AS id, m.message_id=json_extract(r.payload_json,'$.userMessageId') AS opener,
        CASE WHEN json_extract(m.payload_json,'$.createdBy')='agent' AND json_extract(m.payload_json,'$.creationSource')='server'
          AND json_extract(m.payload_json,'$.notification.source.kind')='monitor'
          AND json_extract(m.payload_json,'$.notification.source.otherPullRequests') IS NULL
          AND json_extract(r.payload_json,'$.restartContinuationOfRunId') IS NULL
          THEN json_extract(m.payload_json,'$.notification.source.pullRequest') END AS monitor,
        json_extract(m.payload_json,'$.createdBy')='user' AND json_extract(m.payload_json,'$.creationSource') IN ('web','mobile')
          AND json_extract(m.payload_json,'$.scheduledTaskId') IS NULL
          AND (m.message_id<>json_extract(r.payload_json,'$.userMessageId')
               OR json_extract(r.payload_json,'$.restartContinuationOfRunId') IS NULL) AS owner
      FROM orchestration_v2_projection_runs r
      CROSS JOIN orchestration_v2_projection_provider_threads p ON p.thread_id=r.thread_id AND p.provider_thread_id=r.provider_thread_id
      CROSS JOIN orchestration_v2_projection_messages m ON m.thread_id=r.thread_id AND m.run_id=r.run_id
        AND m.role='user'
      WHERE r.thread_id=? AND r.provider_instance_id=?
        AND json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?
        AND ${match}`)
      .all(thread(), instance, ctx.sessionManager.getSessionFile()!, ...(previous ? [previous] : []));
  } finally {
    db.close();
  }
}

// Rebuild from successful calls on the selected branch, including legacy
// grants. A correction, review or cancellation belongs to just one request.
export function pending(ctx: ExtensionContext) {
  const jobs = new Map<string, Grant>();
  for (const e of ctx.sessionManager.getBranch()) {
    if (e.type !== "message" || e.message.role !== "toolResult" || e.message.isError) continue;
    const { toolName, details } = e.message;
    const ref = details as Grant | Receipt | { status: "cancelled"; request: string } | undefined;
    if (isDispatch(toolName) && ref?.status === "dispatched") jobs.set(ref.request, ref);
    if (currentName(toolName) === control && (ref?.status === "returned" || ref?.status === "cancelled"))
      jobs.delete(ref.request);
  }
  return jobs;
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
// A historical link is evidence only. A revoked attempt can be continued,
// but cannot lend its owner, grant, result or permissions to the new task.
function continuation(ctx: ExtensionContext, callEntry: string, ref: string) {
  const branch = ctx.sessionManager.getBranch();
  const matches = branch.slice(0, branch.findIndex(e => e.id === callEntry)).flatMap(e => {
    if (e.type !== "message" || e.message.role !== "toolResult" || e.message.isError ||
        currentName(e.message.toolName) !== operation) return [];
    const g = e.message.details as Grant | undefined;
    return g?.status === "dispatched" && g.call === e.message.toolCallId && !g.inbox &&
      g.request.startsWith(ref) ? [g] : [];
  });
  requireOk(matches.length === 1, "Use a unique earlier execution from this branch.");
  return bound(ctx, matches[0]).id;
}
// Neither an idle Stop nor interruption of a queued delivery necessarily
// sends an abort to the parent Pi process. Reconcile on the next turn.
function revokeIfStopped(ctx: ExtensionContext, grant: Grant) {
  try {
    const task = projection(grant);
    if (task.stopped) bound(ctx, grant).revoke();
    else if (audioAllowed(grant) && ["completed", "failed", "cancelled", "interrupted"].includes(task.status)) {
      // A crash can leave the private file between creation and publication.
      // Never sweep live requests, or infer a grant from a leftover file.
      const store = bound(ctx, grant), revision = store.revision();
      if (task.status !== "completed" || task.childStatus !== "completed" ||
          !store.hasResult(revision)) store.retireMedia(revision);
    }
  } catch {
    // Missing authority is a hold, never a reason to restart a job.
  }
}
class MissingReceipt extends Error {
  readonly reason?: Failure;
  constructor(reason?: Failure) {
    super("No verified receipt. Reconcile before continuing.");
    this.reason = reason;
  }
}
function completed(ctx: ExtensionContext, grant: Grant, adopting = false) {
  const store = bound(ctx, grant);
  store.current();
  const task = projection(grant);
  requireOk(task.open && task.status === "completed" && task.childStatus === "completed");
  if (adopting) requireOk(!task.queued, "Reconcile queued T3 input before adoption.");
  const revision = store.revision();
  let record: CheckedResult;
  try { record = store.read<CheckedResult>("result-" + revision); }
  catch (error) {
    throw new MissingReceipt(adopting ? undefined : store.failure(revision, task.childSessionFile as string, error as NodeJS.ErrnoException));
  }
  const { receipt, result } = record;
  requireOk(
    isDeepStrictEqual({ ...receipt, ...grant, status: "returned" }, receipt) &&
      receipt.continues === grant.continues &&
      receipt.status === "returned" &&
      receipt.revision === revision &&
      receipt.childSessionFile === task.childSessionFile &&
      receipt.digest === traceHash(receipt.workerFile) &&
      result.length <= 2400,
  );
  return record;
}

function verifiedDelivery(ctx: ExtensionContext, grant: Grant, owner = currentOwner(ctx.sessionManager.getBranch())) {
  const branch = ctx.sessionManager.getBranch(), request = grant.request;
  requireOk(owner);
  const record = completed(ctx, grant, true);
  const {receipt} = record;
  // Other wakes do not supersede this delivery. New owner input does.
  const at = branch.findIndex(e => e.id === owner.id);
  requireOk(at >= 0);
  const delivery = branch.slice(at + 1).findLast(e =>
    e.type === "message" && e.message.role === "user" &&
    deliveries(e.message).some(d => d.request === request));
  const marker = delivery?.type === "message" && deliveries(delivery.message).find(d => d.request === request);
  requireOk(
    delivery && marker && marker.status === "returned" &&
      marker.childThreadId === grant.childThreadId &&
      marker.digest === receipt.digest &&
      marker.revision === receipt.revision &&
      marker.taskId === grant.taskId,
    "No current checked delivery. Reconcile first.",
  );
  return {record, delivery};
}

// Revalidate before completion or publication, including after a restart.
export function requireReviewed(ctx: ExtensionContext) {
  if (topicRepository) stable(ctx);
  requireOk(
    !pending(ctx).size && !ctx.hasPendingMessages() && !ctx.signal?.aborted,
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
  const controls = branch.filter(
    (e) =>
      e.type === "message" &&
      e.message.role === "toolResult" &&
      isExecutionControl(e.message.toolName),
  );
  const last = controls.at(-1);
  requireOk(
    last?.type === "message" && last.message.role === "toolResult" && !last.message.isError,
    "No reviewed execution.",
  );
  const review = last.message.details as Receipt & { acceptedOwner: string; acceptedPayload: string; delivery: string };
  requireOk(!review?.inbox, "A workflow report cannot authorize publication.");
  const latest = branch.findLast((e) => e.type === "message" && e.message.role === "user");
  if (isDispatch(last.message.toolName) && !review?.request) {
    // Synchronous SDK route only. No pre-migration result authorizes a new T3 publication.
    requireOk(!process.env.QQ_PI_PROJECT_ID && review?.status === "returned" && review.owner === latest?.id);
    return;
  }
  // Sibling deliveries and their reviews can arrive in different orders.
  // Only contiguous acceptances under the current owner input qualify.
  // Never look through a new dispatch, failed control, steer or cancellation.
  const owner = currentOwner(branch);
  let writer: Receipt | undefined, current = false;
  for (const entry of controls.reverse()) {
    if (entry.type !== "message" || entry.message.role !== "toolResult" || entry.message.isError ||
        currentName(entry.message.toolName) !== control) break;
    const accepted = entry.message.details as typeof review;
    if (!owner || accepted?.acceptedOwner !== owner.id || accepted.status !== "returned" || accepted.inbox) break;
    const grant = new Handoff(accepted.request).read<Grant>("grant");
    const verified = topicRepository ? verifiedDelivery(ctx,grant) : undefined;
    const {receipt} = verified?.record ?? completed(ctx,grant,true);
    requireOk(isDeepStrictEqual({ ...accepted, ...receipt }, accepted));
    if (verified) requireOk(owner.type === "message" && owner.message.role === "user" &&
      accepted.delivery === verified.delivery.id && accepted.acceptedPayload === hash(JSON.stringify(owner.message.content)));
    if (!receipt.inspection) writer = receipt;
    current ||= latest?.id === accepted.delivery;
    if (writer && current) return writer;
    if (projectName) break;
  }
  requireOk(!review?.inspection, "Read-only work cannot authorize publication.");
  throw Error("No current reviewed execution.");
}

const createPR = prefix + "pull_request_create", mergePR = prefix + "pull_request_merge", readPR = prefix + "pull_request_read";
const repository = topicRepository ?? "hypermemetic-ai/qq-workflows";
const listPR = prefix + "pull_request_list";
export const topicTools = [createPR,readPR,mergePR,listPR,prefix+"watch_pull_request",prefix+"unwatch_pull_request",prefix+"ci_logs"];
type Topic = {head: string; branch: string};
type Approval = Topic & {
  owner: string; payload: string; seat: string; writer: string; digest: string; call: string;
  repository: string; number: number; base: string;
};
function identity(pr: Record<string, unknown>) {
  return pr?.host === "github.com" && pr.repository === repository && typeof pr.number === "number" &&
    Number.isSafeInteger(pr.number) && pr.number > 0 && pr.url === `https://github.com/${repository}/pull/${pr.number}`;
}

// A merge-only exception. Start at a successful, signed PR creation, not
// at a reader's receipt. Every intervening dispatch needs its own current
// delivery and acceptance. No crossing a different writer, report or steer.
function reviewedMerge(ctx: ExtensionContext, seat: Seat, call: string, args: Record<string, unknown>) {
  stable(ctx);
  // Only this merge can look through a server watch wake. It still needs
  // the original owner, the signed approval and a fresh read of that head.
  const branch = ctx.sessionManager.getBranch();
  const owner = currentOwner(topicRepository ? branch.filter(e => !(e.type === "message" &&
    e.message.role === "user" && "qqWatch" in e.message)) : branch);
  const created = owner && branch.slice(branch.indexOf(owner) + 1).findLast(e => e.type === "message" &&
    e.message.role === "toolResult" && !e.message.isError && e.message.toolName === createPR);
  const after = created && branch.slice(branch.indexOf(created) + 1);
  if (created?.type !== "message" || created.message.role !== "toolResult" ||
      !after || (!topicRepository && !after.some(e => e.type === "message" && e.message.role === "toolResult" && isExecutionControl(e.message.toolName)))) {
    requireOk(!topicRepository, "No approved project PR.");
    requireReviewed(ctx); // Ordinary writer path. No rights acquired by reviewing.
    return;
  }
  const batch = branch.findLast(e => e.type === "message" && e.message.role === "assistant");
  const calls = batch?.type === "message" && batch.message.role === "assistant" && batch.message.content.filter(c => c.type === "toolCall");
  requireOk(owner?.type === "message" && owner.message.role === "user" && !pending(ctx).size &&
    calls && calls.length === 1 && calls[0].id === call && calls[0].name === mergePR);
  const writer = (created.message.details as {writer?: string})?.writer;
  requireOk(writer);
  const store = new Handoff(writer), pin = store.read<Approval>("merge-" + hash(created.message.toolCallId));
  const {record:{receipt}} = verifiedDelivery(ctx,store.read<Grant>("grant"),owner);
  requireOk(pin.call === created.message.toolCallId && pin.writer === writer && receipt.request === writer &&
    !receipt.inspection && !receipt.inbox && receipt.digest === pin.digest && receipt.effort === ctx.thinkingLevel && pin.seat === seat(ctx) &&
    pin.owner === owner.id && pin.payload === hash(JSON.stringify(owner.message.content)) &&
    pin.repository === repository && pin.base === "main" && args.number === pin.number &&
    (args.repository ?? repository) === repository && args.expectedHeadSha === pin.head &&
    Object.keys(args).every(k => ["number", "repository", "expectedHeadSha", "method", "auto", "stack"].includes(k)) &&
    !args.auto && !args.stack);
  const open = new Map<string,Grant>();
  let reviewed = false, read = false;
  for (const e of after) {
    if (e.type !== "message") continue;
    const m = e.message;
    if (m.role === "user") {
      if (topicRepository && "qqWatch" in m) {
        requireOk("qqOwnerHold" in m && m.qqWatch === `${pin.number}:${pin.head}`);
        read = false;
        continue;
      }
      const notices = deliveries(m);
      requireOk(notices.length && notices.every(d => d.status === "returned" && open.has(d.request)));
    }
    if (m.role !== "toolResult") continue;
    if (m.toolName === mergePR) {
      // Only a signed local preflight hold can establish no merge was sent.
      // Keep older pending-check holds valid across an adapter upgrade.
      const hold = m.details as {waitingForChecks?:string; waitingForHost?:string};
      const wait = hold?.waitingForChecks ?? hold?.waitingForHost;
      requireOk(topicRepository && m.isError && wait);
      const proof = store.readSigned<string>("merge-wait-" + hash(m.toolCallId));
      requireOk(proof.tag === wait && proof.value === pin.call);
      read = false;
      continue;
    }
    requireOk(m.toolName !== createPR);
    if (topicRepository && m.toolName === readPR) read = !m.isError &&
      (m.details as {reviewed?:string})?.reviewed === `${pin.number}:${pin.branch}:${pin.base}:${pin.head}`;
    if (!isExecutionControl(m.toolName)) continue;
    requireOk(!m.isError);
    const ref = m.details as Grant | Receipt;
    if (m.toolName === operation) {
      requireOk(ref.status === "dispatched" && !ref.inbox && ref.owner === owner.id && ref.call === m.toolCallId &&
        ref.effort === receipt.effort && !open.has(ref.request) &&
        (ref.inspection === "read-only" || ref.inspection === "review"));
      open.set(ref.request,ref);
    } else {
      const grant = open.get(ref.request);
      requireOk(m.toolName === control && grant);
      const {record,delivery} = verifiedDelivery(ctx,grant,owner);
      requireOk(record.receipt.errors === 0 && isDeepStrictEqual(ref,{...record.receipt,
        acceptedOwner:pin.owner,acceptedPayload:pin.payload,delivery:delivery.id}));
      open.delete(ref.request);
      reviewed = true;
    }
  }
  if (topicRepository) requireOk(read, "Read the current PR before merge.");
  requireOk((topicRepository || reviewed) && !open.size);
  return pin;
}

export default function background(pi: ExtensionAPI, primary: readonly string[], seat?: Seat,
    checkout?: (ctx:ExtensionContext,signal?:AbortSignal) => Promise<Topic>,
    projectTopic?: (ctx:ExtensionContext,signal:AbortSignal | undefined,writer:Receipt,
      action:"prepare"|"verify",expected?:string) => Promise<Topic>) {
  const exposed = [operation, ...(projectName ? [] : [report]), control, gitTool, ...primary];
  const nested = new Map<string, string>();
  let discovered = false,
    launching = false;
  let methods: string[] | undefined;
  filterRetired(pi);
  let priorOwner: string | undefined;
  pi.on("session_start", (_, ctx) => {
    priorOwner = ctx.mode === "rpc" ? currentOwner(ctx.sessionManager.getBranch())?.id : undefined;
    pi.setActiveTools(exposed);
  });
  // Sequential calls in one assistant batch may not see sibling results
  // until turn_end. Reserve each successful launch and control immediately.
  const started = new Map<string, Grant>(), controlled = new Set<string>();
  const registerReader = readerWave();
  pi.on("turn_end", () => {
    started.clear();
    controlled.clear();
  });
  const attach = foregroundPayload(pi, thread);
  let sharedSystem: string | undefined;
  let accepted: {call:string; request:string} | undefined;
  const witness = seat && architectFork(pi, seat, exposed, () => sharedSystem, (ctx,call,request) =>
    accepted?.call === call && accepted.request === request && !ctx.hasPendingMessages() && !pending(ctx).size);
  pi.on("tool_call", (e, ctx) => {
    if (e.toolName === createPR || (e.toolName === mergePR && !topicRepository && (!seat || !checkout || projectName))) requireReviewed(ctx);
    const ok = e.parentToolCallId !== undefined ? nested.get(e.parentToolCallId) === e.toolName :
      exposed.includes(e.toolName) && (!seat || pi.getActiveTools().includes(e.toolName));
    if (!ok) return { block: true, reason: "Use execute or manage_execution." };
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
  // T3 commits each prompt before sending the RPC. Attribute it on arrival:
  // queued steers skip before_agent_start and can all be visible by message_end.
  // Never guess an order from text, timestamps or mutable display ordinals.
  let seenInputs = new Set<string>();
  let ownerQueue: { owner: boolean; queued: boolean; watch?: string }[] | undefined = [];
  pi.on("input", (e, ctx) => {
    if (ctx.mode !== "rpc") return;
    // Stop can drop a queued steer without emitting its message. Never
    // transfer that decision to a later prompt if the queues diverged.
    if (e.streamingBehavior && ownerQueue?.at(-1)?.queued && !ctx.hasPendingMessages()) ownerQueue = undefined;
    let owner = false, watch: string | undefined;
    try {
      const rows = projectedInputs(ctx);
      const openers = rows.filter(r => r.opener);
      if (openers.length === 1 && e.source === "rpc") {
        const id = String(openers[0].id);
        if (!seenInputs.has(id) && !e.streamingBehavior && rows.length === 1) {
          // A rejected preflight may have had no message_end or agent_settled.
          ownerQueue = [];
          seenInputs = new Set([id]);
          owner = !!openers[0].owner;
          if (topicRepository && !owner && openers[0].monitor) {
            const pr = JSON.parse(String(openers[0].monitor));
            if (pr.host === "github.com" && pr.repository === topicRepository && !pr.watchEnded &&
                Number.isSafeInteger(pr.number) && /^[a-f0-9]{40}$/.test(pr.headSha)) watch = `${pr.number}:${pr.headSha}`;
          }
        } else if (seenInputs.has(id)) {
          const fresh = rows.filter(r => !seenInputs.has(String(r.id)));
          if (fresh.length === 1) {
            seenInputs.add(String(fresh[0].id));
            owner = !!fresh[0].owner;
          }
        }
      }
    } catch { /* Missing provenance is a hold. */ }
    ownerQueue?.push({owner, watch, queued: !!e.streamingBehavior});
  });
  pi.on("agent_settled", () => { ownerQueue = []; });
  pi.on("message_end", ({ message: m }, ctx) => {
    if (m.role === "toolResult" && isExecutionControl(m.toolName)) {
      const { nestedCalls, ...compact } = m;
      return { message: compact };
    }
    if (m.role !== "user") return;
    const input = ctx.mode === "rpc" ? ownerQueue?.shift() : {owner:true};
    if (input?.watch) return {message:{...m,qqOwnerHold:true,qqWatch:input.watch}};
    const owner = input?.owner;
    const body =
      typeof m.content === "string" ? m.content : m.content.map((c) => (c.type === "text" ? c.text : "")).join("");
    if (!body.startsWith("Delegated task node:delegated-task:")) {
      if (owner) {
        // A new genuine input supersedes already delivered reviews, not
        // still-running workers. Never retire a blob on a mere peer/CLI note.
        if (!projectName) {
          for (const job of pending(ctx).values()) {
            if (!audioAllowed(job)) continue;
            const returned = ctx.sessionManager.getBranch().some(entry => entry.type === "message" &&
              deliveries(entry.message).some(d => d.request === job.request && d.status === "returned"));
            if (returned) try {
              const store = bound(ctx, job);
              store.retireMedia(store.revision());
            } catch { /* Authority checks still reject the old delivery. */ }
          }
        }
        return;
      }
      return { message: { ...m, qqOwnerHold: true } };
    }
    // T3's wake is the only delivery path. Never use its free text or an
    // assistant's claimed task id as proof of a result or a new owner turn.
    const markers: Delivery[] = [], notes: string[] = [];
    const seen = new Set(ctx.sessionManager.getBranch().flatMap(e =>
      e.type === "message" ? deliveries(e.message).map(d => d.request) : []));
    // T3 may combine sibling completions in one message. Body text (which
    // includes arbitrary child output) is only a hint; check exact server
    // ownership and membership for each ID, and never forward the raw body.
    for (const grant of pending(ctx).values()) {
      if (!body.includes(grant.taskId)) continue;
      let state;
      try { state = projection(grant, body); } catch { continue; }
      const { request, taskId, childThreadId } = grant;
      const marker: Delivery = { request, taskId, childThreadId, status: "ignored" };
      markers.push(marker);
      if (!state.open || seen.has(request)) continue;
      try {
        const record = completed(ctx, grant);
        const { receipt, result, media } = record;
        if (media) readAudio(new Handoff(request), record);
        marker.status = "returned";
        marker.digest = receipt.digest;
        marker.revision = receipt.revision;
        notes.push(`Checked execution ${request}: receipt verified, not the conclusion. Not owner input. Review against newer input, accept or cancel, then continue open work.${media ? " WAV available: listen before acceptance." : ""}\n${result}`);
      } catch (error) {
        marker.status = "failed";
        const reason = error instanceof MissingReceipt && error.reason ? ` (${error.reason})` : "";
        const status = state.childStatus === "cancelled" ? "interrupted" : state.status;
        notes.push((grant.inbox ? `Private case issue-${hash(request)}: ` : "") +
          `Execution ${request} ${status} without a verified receipt${reason}. This is an automatic notice, not owner input. Reconcile side effects and cancel before retrying.`);
      }
    }
    const note = notes.join("\n\n") || "Unverified or stale T3 completion. Do not rely on it; reconcile the task.";
    const delivery = markers.length === 1 ? markers[0] : markers;
    return { message: { ...m, content: [text(note)], ...(markers.length ? { qqDelivery: delivery } : { qqOwnerHold: true }) } };
  });
  // Snapshot before parent-only reminders, project guidance and T3's bridge.
  // The worker loads its own bridge and registered passages exactly once.
  pi.on("before_agent_start", (e, ctx) => {
    sharedSystem = e.systemPrompt;
    const jobs = pending(ctx);
    if (!jobs.size) return;
    for (const job of jobs.values()) revokeIfStopped(ctx, job);
    const reminder = `Execution ${[...jobs.keys()].join(", ")} pending. Use manage_execution for corrections, cancellation or review. Do not poll.`;
    // A forced prompt folds all updates into the head of the next request.
    // Use Pi's native developer-section delta instead, including on removal.
    // Project leads already force a private prompt outside the shared journal.
    if (projectName) return { systemPrompt: e.systemPrompt + "\n" + reminder };
    e.systemPromptOptions.sections.pending_executions = reminder;
  });
  pi.registerTool({
    name: operation,
    label: "execute",
    exposure: "model-only",
    executionMode: "sequential",
    description: projectName ?
      "Background task. For parallel checkout reads, start constraints with a line: read-only (or review for a reviewer). Results arrive automatically." :
      "Background task. Run independent tasks together. First line of constraints: investigate for shell with scratch writes, read-only or review for checkout reads. One shared writer. Results arrive automatically.",
    ...executeInput,
    parameters: Type.Object({ ...executeInput.parameters.properties,
      role: Type.Optional(Type.Union(roles.map(role => Type.Literal(role)), {
        description: "Defaults to implementation, research for inspections, review for review. Review is read-only.",
      })),
      workType: Type.Optional(Type.String({ minLength: 1,
        description: "Exact configured method for specialist work. Omit for ordinary work." })),
      continues: Type.Optional(Type.String({ pattern: "^[a-f0-9-]{8,36}$",
        description: "Only when continuing earlier work, give that attempt's ID or unique prefix." })),
    }, { additionalProperties: false }),
    async execute(call, input, signal, _update, ctx) {
      return dispatch(call, input, signal, ctx);
    },
  });
  if (!projectName) pi.registerTool({
    name: report,
    label: "report workflow issue",
    exposure: "model-only",
    executionMode: "sequential",
    description: "Report one observed workflow failure privately in one sentence. No repair or publication.",
    parameters: Type.Object({ issue: Type.String({ minLength: 1, maxLength: 500 }) }),
    async execute(call, { issue }, signal, _update, ctx) {
      return dispatch(call, { issue }, signal, ctx);
    },
  });
  async function dispatch(call: string, input: Execution | { issue: string },
                          signal: AbortSignal | undefined, ctx: ExtensionToolContext) {
    const selected = stable(ctx, signal);
    const reporting = "issue" in input;
    requireOk(!reporting || !projectName);
    const first = !reporting && input.constraints?.split("\n", 1)[0].trim();
    requireOk(!projectName || first !== "investigate", "Parallel shell requires Workflows.");
    const requested = !reporting ? input.role : undefined;
    const workType = !reporting ? input.workType : undefined;
    requireOk(!(first === "review" && requested && requested !== "review") &&
      !(requested === "review" && first === "investigate"), "Conflicting review scope.");
    const inspection = requested === "review" ? "review" :
      first === "read-only" || first === "review" || first === "investigate" ? first : undefined;
    const jobs = new Map([...pending(ctx), ...started]);
    // Old grants without an inspection scope reserve the writer too.
    const compatible = [...jobs.values()].every(job => !reporting && !job.inbox &&
      (projectName ? inspection && job.inspection : inspection || job.inspection));
    requireOk(!launching && compatible,
      "Review or cancel the conflicting outstanding execution first.");
    requireOk(jobs.size < 5 || (jobs.size === 5 && inspection === "review"),
      "Five outstanding checks; only one additional reviewer is allowed.");
    const { refs: design, history, raw } = project(ctx, call, reporting ? report : operation, inspection);
    const refs: Snapshot["refs"] = design;
    if (sharedSeat) refs.projectPin = process.env.QQ_PI_PROJECT_PIN;
    if (!reporting && (input.continues !== undefined || "continues" in raw)) {
      requireOk(input.continues && input.continues === raw.continues && /^[a-f0-9-]{8,36}$/.test(input.continues));
      refs.continues = continuation(ctx, refs.callEntry, input.continues);
    }
    if (refs.owner === priorOwner) {
      const prior = projectedInputs(ctx, priorOwner);
      requireOk(prior.length === 1 && prior[0].owner, "Unverified prior input. Reconcile in a fresh turn.");
    }
    const { title, prompt: taskText, outcome } = reporting
      ? { title: "Report a workflow issue", prompt: "Check the evidence and file one private workflow report if supported.", outcome: input.issue }
      : assignment(input, raw);
    const purpose = reporting ? { inbox: destination(selected.project) } : {};
    const store = new Handoff(undefined, true);
    launching = true;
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
        // Older bridges don't persist assignment metadata or advertise methods.
        // Keep their exact public task, signed grant and journal format.
        const delegate = pi.getAllTools?.().find(t => t.name === prefix + "delegate_task");
        const schema = delegate?.parameters as {properties?: Record<string, unknown>} | undefined;
        methods = Array.isArray(cap.workTypes) && cap.workTypes.every((x: unknown) => typeof x === "string")
          ? cap.workTypes : schema?.properties?.workType ? [] : undefined;
        discovered = true;
      }
      requireOk(!requested || methods, "T3 assignment roles unavailable on this host.");
      requireOk(workType === undefined || methods?.includes(workType),
        methods?.length ? "Choose a configured workType: " + methods.join(", ") : "No workTypes available.");
      const role = methods && !reporting ? requested ?? (inspection === "review" ? "review" :
        inspection ? "research" : "implementation") : undefined;
      if (role) refs.role = role;
      if (workType) refs.workType = workType;
      // T3's taskPrompt renders the role in both the projected task and RPC
      // opener. Sign the selectors, verify the exact rendered text, and keep
      // the private assignment (outcome) independent of that presentation.
      const prompt = role && role !== "general" ? `Act as the ${role} sub-agent for this task.\n\n${taskText}` : taskText;
      requireOk(!signal?.aborted && isDeepStrictEqual(route(ctx), selected));
      const request = store.id;
      const system = sharedSystem;
      requireOk(system);
      const tag = store.save("snapshot", {
        ...selected,
        fork: !reporting ? witness?.(ctx, call) : undefined,
        cleanBase: projectName && !inspection ? projectIndex() : undefined,
        audio: !projectName && !inspection && !reporting ? "wav-v1" : undefined,
        ...purpose,
        thread: thread(),
        refs,
        history,
        outcome,
        request,
        system,
      } satisfies Snapshot);
      if (inspection) {
        try { registerReader(store, jobs, ctx, system, refs.callEntry); } catch { /* optional checkpoint */ }
      }
      const snapshotHash = snapshotDigest(tag, inspection);
      const task = await invoke(
        ctx,
        call,
        "delegate_task",
        {
          task: taskText,
          ...(role ? {role} : {}),
          ...(workType ? {workType} : {}),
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
      started.set(request, grant);
      return reply(`Started ${request}. ${task.next}`, grant);
    } catch (error) {
      discovered = false;
      store.revoke();
      throw error;
    } finally {
      launching = false;
    }
  }
  pi.registerTool({
    name: control,
    label: "review work",
    exposure: "model-only",
    executionMode: "sequential",
    description:
      "Use instruction to steer a correction or accept after reviewing delivery and newer input. Cancel on stop or conflict." +
      (projectName ? "" : " Listen requests a pending WAV before acceptance; use alone."),
    parameters: Type.Object({
      request: Type.String(),
      action: Type.String({ enum: ["steer", "cancel", "accept", ...(projectName ? [] : ["listen"])] }),
      instruction: Type.Optional(Type.String({ minLength: 1, maxLength: 4000 })),
      summary: Type.Optional(Type.String({ minLength: 1, maxLength: 180,
        description: "Public correction for steer only. Omit for private work." })),
    }),
    async execute(call, { request, action, instruction, summary }, signal, _update, ctx) {
      const grant = pending(ctx).get(request);
      requireOk(grant && !controlled.has(request));
      controlled.add(request);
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
      const owner = currentOwner(branch);
      if (action === "listen") {
        requireOk(audioAllowed(grant) && !instruction && !summary);
        stable(ctx, signal);
        const {record, delivery} = verifiedDelivery(ctx, grant);
        requireOk(record.media, "No pending WAV.");
        readAudio(store, record);
        const text = "Pending WAV requested; only assess sound if attached. Not acceptance.";
        attach(ctx, call, text, live => {
          stable(live, signal);
          requireOk(isDeepStrictEqual(pending(live).get(request), grant));
          const current = verifiedDelivery(live, grant);
          requireOk(current.delivery.id === delivery.id && isDeepStrictEqual(record, current.record));
          return readAudio(store, current.record);
        });
        return reply(text, {status:"listening", request});
      }
      if (action === "steer") {
        let sending = false;
        try {
          stable(ctx, signal);
          const state = projection(grant);
          requireOk(owner && instruction && instruction.trim() && state.open && state.status === "running");
          const revision = store.revision() + 1;
          const detail = grant.inbox ? "Recheck the evidence for this private report."
            : displayLine(summary ?? "", instruction) ?? "Apply the revised instructions and check the result again.";
          const message = grant.presentation && `Correction ${revision}: ${detail}`;
          const tag = store.save("steer-" + revision, { revision, instruction, owner: owner.id, message } satisfies Correction);
          if (audioAllowed(grant)) store.retireMedia(revision - 1);
          // An already-running old worker still expects its original envelope.
          sending = true;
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
        } catch {
          store.revoke();
          const outcome = sending ? "Correction delivery uncertain." : "Correction not sent.";
          throw Error(`${outcome} Execution revoked. Reconcile side effects and cancel before retrying.`);
        }
      }
      stable(ctx, signal);
      requireOk(action === "accept" && owner?.type === "message" && owner.message.role === "user" && instruction?.trim());
      const {record, delivery} = verifiedDelivery(ctx, grant);
      const {receipt,media} = record;
      if (media) {
        readAudio(store,record);
        store.retireMedia(receipt.revision);
      }
      const ref = {
        ...receipt,
        acceptedOwner: owner.id,
        acceptedPayload: hash(JSON.stringify(owner.message.content)),
        delivery: delivery.id,
      };
      pi.appendEntry("qq.execution", ref);
      // Only this process's verified acceptance can end a shared epoch.
      if (!receipt.inbox) accepted = {call,request};
      return reply("Accepted.", ref);
    },
  });

  if (!checkout || (projectName ? !topicRepository || !projectTopic : !seat)) return;
  const signingSeat:Seat = seat ?? (ctx => hash(JSON.stringify([sharedSeat,route(ctx),process.env.QQ_PI_PROJECT_PIN])));
  async function verifyPR(ctx: ExtensionToolContext, call: string, pin: Approval, signal?: AbortSignal, merge = false) {
    const target = {repository,number:pin.number};
    const pr = await invoke(ctx,call,"pull_request_read",target,signal);
    requireOk(identity(pr) && pr.number === pin.number && pr.state === "open" && pr.isDraft === false &&
      pr.headSha === pin.head && pr.headBranch === pin.branch && pr.baseBranch === pin.base);
    // A pending read can avoid a submission. Cached detail and list results
    // cannot authorize one: the checked host action verifies fresh readiness.
    if (merge && topicRepository && Number.isSafeInteger(pr.checks?.pending) && pr.checks.pending > 0) return;
    return target;
  }
  return (tool: ToolDefinition<any,any>,
      checkedMerge?: () => ToolDefinition<any,any>["execute"] | undefined): ToolDefinition<any,any> => {
    // Nested calls use Pi's validation and hooks, not a second forge client.
    if (topicRepository && tool.name !== createPR && tool.name !== mergePR) return {
      ...tool,exposure:tool.name === readPR || tool.name === listPR ? "direct" : "model-only",
      async execute(call,args,signal,update,ctx) {
        stable(ctx,signal);
        requireOk(args.environmentId === undefined && args.threadId === undefined &&
          (args.repository ?? repository) === repository && (args.host ?? "github.com") === "github.com");
        if (tool.name !== listPR) {
          requireOk(Number.isSafeInteger(args.number) && args.number > 0 &&
            (args.url === undefined || args.url === `https://github.com/${repository}/pull/${args.number}`),
            "Supply this project's PR number.");
          args = {...args,repository};
        }
        const out = await tool.execute(call,args,signal,update,ctx);
        stable(ctx,signal);
        if (out.isError) return out;
        const part = out.content[0], pr = part?.type === "text" && JSON.parse(part.text);
        if (tool.name === listPR) {
          requireOk(pr.pullRequests.every((row:any) => row.url === `https://github.com/${repository}/pull/${row.number}`));
          return out;
        }
        requireOk(identity(pr) && pr.number === args.number);
        if (tool.name !== readPR || pr.state !== "open" || pr.isDraft !== false) return out;
        return {...out,details:{...out.details,reviewed:`${pr.number}:${pr.headBranch}:${pr.baseBranch}:${pr.headSha}`}};
      }
    };
    if (tool.name === readPR) return {...tool,exposure:"direct"};
    if (tool.name === createPR) return {...tool,executionMode:"sequential",async execute(call,args,signal,update,ctx) {
      let prepared: Topic | undefined;
      if (topicRepository) {
        stable(ctx,signal);
        const active = pi.getActiveTools();
        requireOk([createPR,readPR,mergePR].every(name => active.includes(name)), "T3 PR tools unavailable.");
        const writer = requireReviewed(ctx), entries = ctx.sessionManager.getBranch();
        const batch = entries.findLast(e=>e.type === "message" && e.message.role === "assistant");
        const calls = batch?.type === "message" && batch.message.role === "assistant" && batch.message.content.filter(c=>c.type === "toolCall");
        requireOk(writer && writer.effort === ctx.thinkingLevel && calls && calls.length === 1 && calls[0].id === call &&
          calls[0].name === createPR && typeof args.title === "string" && args.title.trim() && typeof args.body === "string" &&
          (args.base ?? "main") === "main" && !args.private && !args.draft &&
          Object.keys(args).every(k=>["base","head","title","body","private","draft"].includes(k)));
        prepared = await projectTopic!(ctx,signal,writer,"prepare",args.head);
        stable(ctx,signal);
        requireOk(requireReviewed(ctx)?.digest === writer.digest);
        args = {head:prepared.branch,base:"main",title:args.title,body:args.body};
      }
      const out = await tool.execute(call,args,signal,update,ctx);
      if (topicRepository && out.isError) return out;
      try {
        const part = out.content[0], pr = part?.type === "text" && JSON.parse(part.text);
        requireOk(!out.isError && out.details?.server === "t3-code" && out.details.tool === "pull_request_create" &&
          args.environmentId == null && !args.private && (args.base ?? "main") === "main" && identity(pr) && typeof pr.created === "boolean");
        const entries = ctx.sessionManager.getBranch(), owner = currentOwner(entries);
        const commit = entries.findLast(t => t.type === "message" && t.message.role === "toolResult" &&
          t.message.toolName === gitTool && (t.message.details as {writer?: string})?.writer);
        requireOk(commit?.type === "message" && commit.message.role === "toolResult" && !commit.message.isError &&
          owner?.type === "message" && owner.message.role === "user");
        const {head,branch} = prepared ?? await checkout(ctx,signal);
        const writer = requireReviewed(ctx);
        requireOk(writer && writer.effort === ctx.thinkingLevel && (args.head ?? branch) === branch && pr.headBranch === branch &&
          isDeepStrictEqual(commit.message.details,{head,writer:writer.request,digest:writer.digest}));
        const pin: Approval = {head, branch, owner:owner.id, payload:hash(JSON.stringify(owner.message.content)), seat:signingSeat(ctx),
          writer:writer.request, digest:writer.digest, repository, number:pr.number, base:"main", call};
        await verifyPR(ctx,call,pin,signal);
        if (topicRepository) requireOk(isDeepStrictEqual(prepared,await projectTopic!(ctx,signal,writer,"verify")));
        requireOk(!signal?.aborted && pin.seat === signingSeat(ctx) && requireReviewed(ctx)?.digest === pin.digest);
        new Handoff(writer.request).save("merge-"+hash(call),pin);
        return {...out,details:{...out.details,writer:writer.request}};
      } catch {
        if (topicRepository) throw Error("Topic push or PR may have succeeded. Reconcile before continuing; no merge approved.");
        return out; // Workflows' ordinary path gets no merge exception.
      }
    }};
    if (tool.name !== mergePR) return tool;
    return {...tool,executionMode:"sequential",async execute(call,args,signal,update,ctx) {
      const pin = reviewedMerge(ctx,signingSeat,call,args);
      const submit = topicRepository ? checkedMerge?.() : tool.execute;
      if (pin) {
        const target = submit && await verifyPR(ctx,call,pin,signal,true);
        if (!target) {
          requireOk(topicRepository && !signal?.aborted && isDeepStrictEqual(reviewedMerge(ctx,signingSeat,call,args),pin));
          const tag = new Handoff(pin.writer).save("merge-wait-" + hash(call),pin.call);
          return {...(submit
            ? reply("Checks pending; merge not sent. Watch the PR and read it again after checks finish.", {waitingForChecks:tag})
            : reply("T3 checked merge v1 unavailable. Merge not sent. Hold for host support.", {waitingForHost:tag})),
            isError:true};
        }
        const actual = topicRepository ? await projectTopic!(ctx,signal,
          completed(ctx,new Handoff(pin.writer).read<Grant>("grant"),true).receipt,"verify") : await checkout(ctx,signal);
        requireOk(isDeepStrictEqual(actual,{head:pin.head,branch:pin.branch}));
        requireOk(!signal?.aborted && isDeepStrictEqual(reviewedMerge(ctx,signingSeat,call,args),pin));
        args = {...target,expectedHeadSha:pin.head,...(args.method ? {method:args.method} : {}),
          ...(topicRepository ? {expectedBaseBranch:pin.base,expectedHeadBranch:pin.branch} : {})};
        // Each writer has one signed commit. Creating the PR again can return
        // the same PR under a new call ID, even after a lost merge response.
        if (topicRepository) requireOk(new Handoff(pin.writer).publish("merge-attempt",{head:pin.head,create:pin.call,call}),
          "Merge previously reserved. Reconcile; do not repeat it.");
      }
      requireOk(submit && (!topicRepository || pin));
      const out = await submit(call,args,signal,update,ctx);
      if (topicRepository && !out.isError) {
        const part = out.content[0], merged = part?.type === "text" && JSON.parse(part.text);
        requireOk(identity(merged) && merged.number === pin?.number && merged.state === "merged",
          "Merge not confirmed. Read the PR; do not repeat the merge.");
      }
      return out;
    }};
  };
}
