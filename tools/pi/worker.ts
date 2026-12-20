// This is the app-owned Pi child, not a second agent inside a parent tool.
import { accessSync, constants, realpathSync, statSync } from "node:fs";
import { delimiter, isAbsolute, join, relative, resolve } from "node:path";
import { isDeepStrictEqual } from "node:util";
import type { AgentMessage } from "@earendil-works/pi-agent-core";
import { validateToolArguments, type ToolCall } from "@earendil-works/pi-ai";
import type { ExtensionAPI, ExtensionContext, SessionManager } from "@earendil-works/pi-coding-agent";
import { reporter, reporting, reportTools } from "./report.ts";
import { measureHead, workerFork, type Seat } from "./fork.ts";
import { joinWave } from "./checkpoint.ts";
import { audioAllowed, audioBash, foregroundPayload, publishAudio } from "./audio.ts";
import { createTrace, currentRules, direction, directionRule, filterRetired, findingRule, guardedBash, ordinary, summary } from "./execution.ts";
import {
  Handoff,
  inheritedHistory,
  hash,
  snapshotDigest,
  traceHash,
  projection,
  projectIndex,
  requireOk,
  route,
  thread,
  verifyMessage,
  type Correction,
  type Grant,
  type Snapshot,
  type Receipt,
} from "./handoff.ts";

// Pi runs offline: it cannot fetch absent rg/fd. Advertising those tools
// caused repeated failed searches even after a successful read.
export function workerTools(agentDir: string, path: string) {
  const dirs = path.split(delimiter).filter(isAbsolute);
  function executable(file: string) {
    try {
      accessSync(file, constants.X_OK);
      return statSync(file).isFile();
    } catch {
      return false;
    }
  }
  function available(name: string, ...aliases: string[]) {
    return executable(join(agentDir, "bin", name)) ||
      dirs.some((dir) => [name, ...aliases].some((candidate) => executable(join(dir, candidate))));
  }
  const tools = new Set(ordinary);
  if (!available("rg")) tools.delete("grep");
  if (!available("fd", "fdfind")) tools.delete("find");
  return tools;
}

export default function worker(pi: ExtensionAPI, request: string, projectGuidance?: string, seat?: Seat) {
  let tools = workerTools(process.env.PI_CODING_AGENT_DIR!, process.env.PATH ?? "");
  let issue: ReturnType<typeof reporter> | undefined;
  const failures: string[] = [];
  const store = new Handoff(request);
  let grant: Grant, snapshot: Snapshot, trace: SessionManager;
  let staged: Receipt["staged"], share: ReturnType<typeof joinWave> | undefined;
  let sources: WeakSet<object> | undefined, first = true;
  let revision = 0,
    checked = false,
    lastError = false,
    denied = false,
    errors = 0;
  // Only a correction actually inserted into this child's context can
  // authorize another tool. A queued steer does not ratify the old answer.
  const pending = new Map<string, Correction>();
  const instructions: { raw: AgentMessage; text: string }[] = [];
  function authorized(ctx: ExtensionContext) {
    store.current();
    requireOk(
      !denied &&
        trace &&
        !ctx.signal?.aborted &&
        grant.childThreadId === thread() &&
        grant.request === request &&
        revision === store.revision() &&
        !ctx.hasPendingMessages(),
    );
    requireOk(
      isDeepStrictEqual(store.read("grant"), grant) &&
        isDeepStrictEqual(store.read("claim"), {
          thread: thread(),
          session: ctx.sessionManager.getSessionId(),
        }),
    );
    // A still-running older architect may sign a legacy priority field. It
    // cannot opt a newly launched worker into Fast or block its handoff.
    const { project, cwd, model, effort } = snapshot;
    requireOk(isDeepStrictEqual(route(ctx), { project, cwd, model, effort }));
    const task = projection(grant);
    requireOk(
      task.open &&
        task.status === "running" &&
        task.childStatus === "running" &&
        task.childSessionFile === ctx.sessionManager.getSessionFile(),
    );
    if (snapshot.fork && seat) requireOk(seat(ctx,grant) === snapshot.fork.seat);
    return task.runId;
  }
  const attach = foregroundPayload(pi, () => trace && !denied ? grant.thread : undefined);
  const investigate = () => grant?.inspection === "investigate";
  let take: (() => Buffer | undefined) | undefined;
  pi.on("agent_settled", () => { take?.(); });
  pi.on("session_shutdown", () => { take?.(); });
  pi.on("session_start", () => {
    pi.setActiveTools([]);
  });
  pi.on("input", (e, ctx) => {
    take?.();
    try {
      store.current();
      requireOk(e.source === "rpc" && !e.images?.length && !denied);
      if (!trace) {
        grant = store.read<Grant>("grant");
        requireOk(grant.childThreadId === thread() && grant.request === request && e.text.endsWith("\n\n" + grant.prompt));
        const signed = store.readSigned<Snapshot>("snapshot");
        if (grant.presentation) {
          requireOk(!e.streamingBehavior && grant.presentation.snapshotHash === snapshotDigest(signed.tag, grant.inspection));
          verifyMessage(grant);
        } else requireOk(grant.prompt === `QQ-EXEC:${request}:${signed.tag}`);
        snapshot = signed.value;
        // An older parent treats an unfamiliar scope as ordinary work. Do
        // not turn an investigation into a full-access shell during rollout.
        if (!grant.inbox && /^[^\n]+\n\nConstraints: [^\S\n]*investigate[^\S\n]*(?:\n|$)/.test(snapshot.outcome))
          requireOk(grant.inspection === "investigate");
        requireOk(
          (projectGuidance === undefined || !grant.inbox) && isDeepStrictEqual(snapshot.inbox, grant.inbox) &&
            snapshot.refs.inspection === grant.inspection &&
            snapshot.refs.continues === grant.continues &&
            snapshot.thread === grant.thread &&
            snapshot.request === request &&
            Object.entries(snapshot.refs).every(([k, v]) => grant[k as keyof Grant] === v),
        );
        store.save("claim", { thread: thread(), session: ctx.sessionManager.getSessionId() });
        trace = createTrace(ctx.cwd, grant.parentFile);
        authorized(ctx);
        trace.appendModelChange(ctx.model!.provider, ctx.model!.id);
        trace.appendThinkingLevelChange(snapshot.effort);
        for (const m of snapshot.history) trace.appendMessage(m);
        trace.appendCustomEntry("qq.execution", grant);
        // Derive once after verification and claim, even for an older parent.
        // Foreground, native summary and shared checkpoint must use one view.
        if (snapshot.fork && seat && grant.presentation && !grant.inbox && projectGuidance === undefined)
          sources = new WeakSet(snapshot.history.filter(m => m.role === "user"));
        snapshot = { ...snapshot, history: inheritedHistory(snapshot) };
        if (grant.inspection) {
          requireOk(grant.presentation && !grant.inbox && !snapshot.cleanBase);
          const shell = grant.inspection === "investigate";
          requireOk(shell ? projectGuidance === undefined : grant.inspection === "read-only" || grant.inspection === "review");
          try { share = joinWave(store, snapshot, ctx, projectGuidance); } catch { /* old parent or unavailable cache */ }
          tools = new Set([...tools].filter(t => ["read", "ls", "grep", "find"].includes(t) || (shell && t === "bash")));
        } else if (grant.inbox) {
          issue = reporter(pi, snapshot, grant, trace.getSessionId());
          tools = new Set(reportTools);
        }
        // Register only the granted schema. No audio option on a restricted
        // shell, reporting child, project seat or unclaimed worker.
        if (tools.has("bash")) {
          if (!audioAllowed(grant) || projectGuidance !== undefined || snapshot.audio !== "wav-v1") guardedBash(pi, investigate);
          else take = audioBash(pi, store, ctx => {
            authorized(ctx);
            requireOk(audioAllowed(grant) && !pending.size);
            return revision;
          }, attach);
        }
        pi.setActiveTools([...tools]);
        return { action: "transform", text: snapshot.outcome };
      }
      const next = revision + pending.size + 1;
      const { value: change, tag } = store.readSigned<Correction>("steer-" + next);
      requireOk(change.revision === next);
      if (grant.presentation) {
        requireOk(change.message && e.streamingBehavior === "steer" && e.text.endsWith("\n\n" + change.message));
        verifyMessage(grant, { message: change.message, clientRequestId: hash(tag) });
      } else requireOk(e.text.endsWith(`\n\nQQ-STEER:${request}:${next}:${tag}`));
      const text = `Correction ${change.revision}: ${change.instruction}`;
      pending.set(text, change);
      return { action: "transform", text };
    } catch {
      denied = true;
      pi.setActiveTools([]);
      return {
        action: "transform",
        text: "Execution authority unavailable. Stop without using tools.",
      };
    }
  });
  pi.on("before_agent_start", () => {
    if (!trace || denied) return;
    const scope = grant.inspection === "investigate" ?
      "\nInvestigate independently. Bash runs inside qq-job. Write only in $QQ_JOB_TMP, cleared after each command. No external changes. Check for concurrent edits." :
      grant.inspection ? `\nIndependent ${grant.inspection} task. Inspect only this checkout.` :
      "\nThis is the execution part of the task. Use only the supplied tools within existing permissions. " +
      "Bash runs inside qq-job automatically. Do not nest it. Do not publish. Verify the result.";
    return {
      systemPrompt:
        currentRules(snapshot.system) + (projectGuidance ? "\n\n" + projectGuidance : "") + directionRule +
        (issue ? reporting : scope + (grant.inspection ?
          "\nFile tools: existing checkout paths only. Avoid .git, symlinks and outside paths; a blocked call ends authority." : "") + findingRule(2200)),
    };
  });
  // Label only the child's applied directions, never matching prose in
  // inherited dialogue, checkpoints or tool results. Keep both journals raw.
  function attributed(messages: AgentMessage[]) {
    return messages.map(m => {
      if (m.role !== "user") return m;
      const instruction = instructions.find(i => isDeepStrictEqual(i.raw, m));
      return instruction ? { ...m, content: instruction.text } : m;
    });
  }
  // Native compaction bypasses context and may summarize a split turn separately.
  pi.on("session_before_compact", ({ preparation }) => {
    if (!trace || denied) return { cancel: true };
    preparation.messagesToSummarize = attributed(preparation.messagesToSummarize);
    preparation.turnPrefixMessages = attributed(preparation.turnPrefixMessages);
    if (preparation.previousSummary === undefined)
      preparation.messagesToSummarize = [...structuredClone(snapshot.history), ...preparation.messagesToSummarize];
  });
  filterRetired(pi); // after adding inherited history to native compaction
  pi.on("session_before_compact", async (event, ctx) => {
    if (!share) return;
    try { await share(pi, event, ctx, () => authorized(ctx)); } catch { /* retain the complete native input */ }
  });
  pi.on("context", ({ messages }) => {
    // A resumed process cannot reclaim a worker. Don't replay its raw
    // journal as owner input alongside the denial.
    if (!trace || denied)
      return { messages: messages.at(-1)?.role === "user" ? messages.slice(-1) : attributed(messages) };
    // A cancelled or failed cut leaves the projection (and cache prefix)
    // unchanged. After a committed cut restore only the instructions it took.
    const [first, ...tail] = messages;
    if (first?.role !== "compactionSummary")
      return { messages: [...structuredClone(snapshot.history), ...attributed(messages)] };
    const missing = instructions.map(i => i.raw).filter(m => !tail.some(n => n.role === "user" && isDeepStrictEqual(m, n)));
    return { messages: [first, ...attributed([...missing, ...tail])] };
  });
  pi.on("session_compact", () => { sources = undefined; });
  if (seat) pi.on("before_provider_request", ({payload},ctx) => {
    if (!(payload as any)?.prompt_cache_key) return;
    const initial = first;
    first = false;
    if (!sources || !trace || denied || pending.size) return;
    try {
      authorized(ctx);
      requireOk(isDeepStrictEqual(new Set(pi.getActiveTools()), tools));
      const shaped = workerFork(payload, ctx, snapshot, sources, [...tools]);
      const session = ctx.sessionManager.getSessionId();
      if (initial) {
        try { store.save("prefix", {v:1,session}); } catch { /* optional observation */ }
      }
      // Pi loads the route and worker separately. Bind only this input array:
      // T3 can shallow-copy the outer payload to set a tier. Never serialize
      // the marker or depend on global state or the order of other requests.
      const sample = initial && snapshot.fork?.first;
      let match: boolean | undefined;
      if (sample) measureHead(shaped.input,sample.end,wire => { match = sample.wire === wire; });
      Object.defineProperty(shaped.input, Symbol.for("qq.pi.codex.fork"), {value:{
        request, parent:grant.parent, session,
        observe:initial ? (cached:number | null) => store.save("affinity", sample ? {
          v:2,session,cached,match:match ?? null,opening:sample.opening,
          items:sample.end,fixed:sample.fixed,prior:sample.prior,total:sample.total,
        } : {v:1,session,cached}) : undefined,
      }});
      return shaped;
    } catch { sources = undefined; }
  });
  // Pi validates before tool_call. Its untimed errors also cover a hook
  // denial, unavailable tool, cancellation or a truncated assistant reply.
  // Track only complete, unambiguous built-in reads in the current batch.
  type Read = { call: ToolCall; revision: number; stage: "issued" | "started" | "called" };
  const reads = new Map<string, Read>(), seen = new Set<string>();
  const retry: {path?: string; batch: number}[] = [];
  let batch = 0;
  function builtin() {
    const read = pi.getAllTools().find(t => t.name === "read");
    requireOk(read?.sourceInfo.source === "builtin" && read.sourceInfo.path === "builtin:read" &&
      tools.has("read") && pi.getActiveTools().includes("read"));
    return read;
  }
  pi.on("tool_execution_start", e => {
    const item = reads.get(e.toolCallId);
    if (!item || item.stage !== "issued" || e.parentToolCallId !== undefined || e.toolName !== "read" ||
        !isDeepStrictEqual(e.args,item.call.arguments)) reads.delete(e.toolCallId);
    else item.stage = "started";
  });
  pi.on("tool_call", (e, ctx) => {
    const item = reads.get(e.toolCallId);
    if (item?.stage === "started" && e.toolName === "read" && e.parentToolCallId === undefined) item.stage = "called";
    else reads.delete(e.toolCallId);
    const blocked = { block: true, reason: "Execution superseded or unauthorized. Reconcile before continuing." };
    try { authorized(ctx); } catch { return blocked; }
    try {
      requireOk(e.parentToolCallId === undefined && tools.has(e.toolName));
      if (e.toolName === "bash" && (e.input as {wav?: boolean}).wav) requireOk(take);
      if (grant.inspection && e.toolName !== "bash") {
        // No sibling journals, grants or symlink escapes. Give the built-in
        // tool the checked absolute path (no second ~ or @ expansion).
        const input = e.input as { path?: string };
        const path = resolve(ctx.cwd, input.path || ".");
        const parts = relative(ctx.cwd, path).split("/");
        requireOk(parts[0] !== ".." && !parts.includes(".git") && !/[^\S ]/u.test(path) &&
          !/^[~@]/.test(input.path ?? "") && realpathSync(path) === path);
        const stat = statSync(path);
        requireOk(stat.isFile() || stat.isDirectory());
        input.path = path;
      }
    } catch {
      store.noteFailure(revision, ctx.sessionManager.getSessionFile()!, "scope-blocked");
      return blocked;
    }
  });
  pi.on("tool_execution_end", (e,ctx) => {
    const item = reads.get(e.toolCallId);
    reads.delete(e.toolCallId);
    const untimed = e.isError && e.durationMs === undefined;
    if (!untimed && (e.isError || !retry.length || e.toolName !== "read")) return;
    try {
      // An in-flight call superseded by a steer cannot certify the next revision.
      if (pending.size || revision !== store.revision()) return;
      requireOk(item && item.revision === revision && e.toolName === "read" && e.parentToolCallId === undefined);
      authorized(ctx);
      const read = builtin(), path = item.call.arguments.path;
      if (untimed) {
        requireOk(item.stage === "started");
        // Re-run Pi's own coercing validator, not a test of the error text
        // alone. A successful parse or any other exception stays a denial.
        try { validateToolArguments(read,item.call); }
        catch (error) {
          requireOk(error instanceof Error && error.message.startsWith('Validation failed for tool "read":\n') &&
            isDeepStrictEqual(e.result.content,[{type:"text",text:error.message}]));
          const target = typeof path === "string" ? path : undefined;
          const prior = retry.find(r => r.path === target && r.batch < batch);
          if (prior) prior.batch = batch;
          else retry.push({path: target, batch});
          return;
        }
        denied = true;
      } else if (item.stage === "called" && e.durationMs !== undefined && typeof path === "string") {
        // Parallel end events need not follow issue order. No sibling of
        // the bad call, nor a different file when known, proves a retry.
        const exact = retry.findIndex(r => r.path === path && r.batch < batch);
        const index = exact >= 0 ? exact : retry.findIndex(r => r.path === undefined && r.batch < batch);
        if (index >= 0) retry.splice(index, 1);
      }
    } catch { if (untimed) denied = true; }
  });
  pi.on("message_end", ({ message: m }, ctx) => {
    if (!trace || (m.role !== "user" && m.role !== "assistant" && m.role !== "toolResult")) return;
    if (m.role === "assistant") {
      reads.clear();
      batch++;
      for (const c of m.content) if (c.type === "toolCall") {
        if (seen.has(c.id)) reads.delete(c.id);
        else if (m.stopReason === "toolUse" && c.id && c.name === "read" && c.namespace === undefined && c.argumentsError === undefined)
          reads.set(c.id, {call:c,revision,stage:"issued"});
        seen.add(c.id);
      }
    }
    if (m.role === "user") {
      const text =
        typeof m.content === "string" ? m.content : m.content.map((c) => (c.type === "text" ? c.text : "")).join("");
      const change = pending.get(text);
      if (!denied && (change || (!instructions.length && text === snapshot.outcome)))
        instructions.push({ raw: structuredClone(m), text: direction(text, !!change) });
      if (change) {
        pending.delete(text);
        revision = change.revision;
        issue?.reset();
        checked = lastError = false;
      }
    }
    if (m.role === "toolResult") {
      lastError = m.isError && m.durationMs !== undefined;
      if (m.isError) {
        errors++;
        // Keep arguments, filenames and raw error output in the execution trace.
        if (failures.length < 4) {
          const tail = m.content.at(-1);
          const code = m.toolName === "bash" && tail?.type === "text" &&
            /Command exited with code (\d{1,3})\s*$/.exec(tail.text)?.[1];
          failures.push(code ? `bash exit ${code}` : tools.has(m.toolName) ? m.toolName : "unknown tool");
        }
      }
      checked = !m.isError && (issue ? m.toolName === "prepare_case" :
        ["read", "grep", "ls", "find", "bash"].includes(m.toolName));
      if (projectGuidance !== undefined && snapshot.cleanBase)
        staged = checked ? projectIndex(snapshot.cleanBase) : undefined;
    }
    const last = trace.appendMessage(structuredClone(m));
    if (m.role !== "assistant" || m.stopReason !== "stop" || m.content.some((c) => c.type === "toolCall")) return;
    const workerFile = trace.getSessionFile()!;
    const answer = m.content
      .flatMap((c) => (c.type === "text" ? [c.text] : []))
      .join("\n")
      .trim();
    let result = "No checked return. Reconcile before relying on side effects. Trace " + workerFile;
    try {
      authorized(ctx);
      requireOk(!pending.size);
      if (lastError) store.noteFailure(revision, ctx.sessionManager.getSessionFile()!, "final-check-failed");
      requireOk(answer && checked && !retry.length);
      const record = {
        ...grant,
        status: "returned" as const,
        revision,
        worker: trace.getSessionId(),
        workerFile,
        childSessionFile: ctx.sessionManager.getSessionFile()!,
        ...(staged ? { staged } : {}),
        last,
        errors,
      };
      trace.appendCustomEntry("qq.execution", record);
      const receipt: Receipt = { ...record, digest: traceHash(workerFile) };
      const conclusion = issue ? issue.submit(() => authorized(ctx)) : answer;
      result = summary(conclusion, errors, workerFile, last, 2200, failures);
      const data = take?.();
      if (data) publishAudio(store, {receipt,result}, data, () => authorized(ctx));
      else store.save("result-" + revision, { receipt, result });
    } catch {
      /* A pending steer can still supply a new, checked answer. */
    }
    return { message: { ...m, content: [{ type: "text", text: result }] } };
  });
  return (ctx: ExtensionContext) => {
    if (!trace || denied || grant.inbox) return;
    authorized(ctx);
    return grant;
  };
}
