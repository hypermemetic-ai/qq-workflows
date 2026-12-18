// Workflows-only pilot. A prepared cut is never a new transcript or a source of
// authority: only Pi can append it, at Pi's ordinary automatic cut boundary.
import { createHash, randomUUID } from "node:crypto";
import { lstatSync, readFileSync, realpathSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { getCurrentSystemMessage } from "@earendil-works/pi-ai";
import { buildSessionProjection, calculateContextTokens, compact, estimateTokens, getLatestCompactionEntry,
  getPackageDir, SettingsManager, VERSION, type ExtensionAPI, type ExtensionContext,
  type SessionBeforeCompactEvent, type SessionEntry } from "@earendil-works/pi-coding-agent";

type Preparation = SessionBeforeCompactEvent["preparation"];
type Growth = [elapsed: number, tokens: number, response: number];
type Cut = {
  at: number; window: number; reserve: number; keep: number; tokens: number; growth: Growth[];
  nativeMs: number; streams: number; cutMs: number; replyMs: number; hit: number;
  started: number; ready: number; waste: number; prepareMs: number; tail: number;
};
const elapsed = (start: number) => Math.round(performance.now() - start);
const counts = () => ({started: 0, ready: 0, waste: 0, prepareMs: 0, tail: 0});

// Same verified root identity as the Fast marker, never a project-wide opt-in.
export function pilotDirectory() {
  const { QQ_PI_PROJECT_ID: project, T3CODE_THREAD_ID: thread } = process.env;
  if (!thread || process.env.QQ_PI_REQUEST || process.env.QQ_PI_PROJECT_NAME ||
      process.env.QQ_PI_WORKSPACE !== "1" || process.env.T3_PI_RUNTIME_MODE !== "full-access" ||
      (process.env.T3CODE_HOME || join(homedir(), ".t3")) !== join(homedir(), ".t3") ||
      createHash("sha256").update(`${project}\0${thread}`).digest("hex") !==
        "db68857ffb6362607d3e5d1e869064d6c811a93f6d9ff4b69938e923c3146193") return;
  return join(homedir(), ".local/state/qq-workflows/pi-precompute");
}

function mode(dir: string) {
  try {
    const info = lstatSync(dir), file = join(dir, "mode"), m = lstatSync(file);
    if (info.isDirectory() && realpathSync(dir) === dir && info.uid === process.getuid?.() && !(info.mode & 0o077) &&
        m.isFile() && m.nlink === 1 && m.uid === info.uid && (m.mode & 0o777) === 0o600 && m.size < 16) {
      const value = readFileSync(file, "utf8").trim();
      if (value === "measure" || value === "pilot") return value;
    }
  } catch { /* absent or untrusted is off */ }
}

// Persist only a small numeric ring, not timestamps from an adjacent tool or
// transcript. A cold start, malformed data or missing observations costs a miss.
function load(file: string): Cut[] {
  try {
    const info = lstatSync(file);
    if (!info.isFile() || info.size > 16384 || info.uid !== process.getuid?.() || info.mode & 0o077) return [];
    const rows = JSON.parse(readFileSync(file, "utf8"));
    const numeric = ["at", "window", "reserve", "keep", "tokens", "nativeMs", "streams", "cutMs", "replyMs", "hit", ...Object.keys(counts())];
    if (Array.isArray(rows) && rows.length <= 12 && rows.every(row =>
      Object.keys(row).length === numeric.length + 1 && numeric.every(k => Number.isSafeInteger(row[k])) &&
      Array.isArray(row.growth) && row.growth.length <= 8 && row.growth.every((g: Growth) =>
        Array.isArray(g) && g.length === 3 && g.every(Number.isSafeInteger)))) return rows;
  } catch { /* no baseline */ }
  return [];
}

// Start on the last predicted boundary with enough active time for a full
// summary. Never extrapolate through idle time or beyond one extra retained tail.
export function forecast(cuts: Cut[], growth: Growth[], window: number, settings: Preparation["settings"]) {
  const { reserveTokens, keepRecentTokens } = settings;
  const durations = cuts.filter(c => !c.hit && c.nativeMs > 0 && c.window === window && c.reserve === reserveTokens &&
    c.keep === keepRecentTokens).slice(-3).map(c => c.nativeMs).sort((a,b) => a-b);
  if (durations.length !== 3 || growth.length < 3) return false;
  const [[start, before], [, mid], [end, after]] = growth.slice(-3);
  if (end <= start || before >= mid || mid >= after) return false;
  const remaining = window - reserveTokens - after;
  const ms = remaining * (end - start) / (after - before);
  return remaining <= keepRecentTokens && ms >= durations[1] && ms < durations[1] + (end - start) / 2;
}

// Pi 1.10.0 ignores details from hook cuts. Seed its file sets on *every* next
// cut (including manual, overflow and after opting out). Pi still owns formatting.
function carry(branch: SessionEntry[], p: Preparation) {
  const last = getLatestCompactionEntry(branch);
  const d = last?.details as { qqPrepared?: number; readFiles?: string[]; modifiedFiles?: string[] } | undefined;
  if (!last?.fromHook || d?.qqPrepared !== 1 || !Array.isArray(d.readFiles) || !Array.isArray(d.modifiedFiles)) return;
  for (const path of d.readFiles) if (typeof path === "string") p.fileOps.read.add(path);
  for (const path of d.modifiedFiles) if (typeof path === "string") p.fileOps.edited.add(path);
}

function paired(messages: Preparation["messagesToSummarize"]) {
  const open = new Set<string>();
  for (const m of messages) {
    if (m.role === "toolResult") { if (!open.delete(m.toolCallId)) return false; continue; }
    if (open.size) return false;
    if (m.role === "assistant") for (const block of m.content) if (block.type === "toolCall") {
      if (open.has(block.id)) return false;
      open.add(block.id);
    }
  }
  return !open.size;
}

function tailSize(branch: SessionEntry[], kept: string, summary?: string, limit = Infinity) {
  const {entries, messages} = buildSessionProjection(branch);
  const at = entries.findIndex(e => e.sourceEntry.id === kept);
  const tail = entries.slice(at).flatMap(e => e.messages);
  if (at < 0 || !paired(tail)) return Infinity;
  const size = tail.reduce((n, m) => n + estimateTokens(m), 0);
  if (summary) {
    const system = getCurrentSystemMessage(messages);
    if (size + Math.ceil(summary.length / 4) + (system ? estimateTokens(system) : 0) >= limit) return Infinity;
  }
  return size;
}

// The only private import. Public findCutPoint does not apply edits. If a
// native cut splits a span, retain that entire span instead of requesting a
// second summary. The growing suffix is never appended to this frozen input.
async function prepare(branch: SessionEntry[], settings: Preparation["settings"]) {
  const { prepareCompaction } = await import(join(getPackageDir(), "dist/core/compaction/compaction.js")) as {
    prepareCompaction: (path: SessionEntry[], settings: Preparation["settings"]) => Preparation | undefined;
  };
  let p = prepareCompaction(branch, settings);
  if (p?.isSplitTurn) {
    const keepRecentTokens = p.turnPrefixMessages.reduce((n, m) => n + estimateTokens(m), tailSize(branch, p.firstKeptEntryId));
    if (keepRecentTokens > 2 * settings.keepRecentTokens) return;
    p = prepareCompaction(branch, {...settings, keepRecentTokens});
  }
  if (!p || p.isSplitTurn || !paired(p.messagesToSummarize)) return;
  carry(branch, p);
  return structuredClone(p);
}

const pinned = (ctx: ExtensionContext) => ctx.model?.provider === "openai-codex" && ctx.model.id === "gpt-6.3-astra" &&
  ctx.model.api === "openai-codex-responses" && ctx.thinkingLevel === "xhigh";
const scope = (ctx: ExtensionContext) => JSON.stringify([ctx.sessionManager.getSessionId(), ctx.sessionManager.getSessionFile(),
  ctx.model, ctx.thinkingLevel, ctx.getSystemPrompt()]);
type Candidate = {
  run: AbortSignal; abort: AbortController; signal: AbortSignal; leaf: string; depth: number; scope: string;
  settings: Preparation["settings"]; ready?: { prefix: Preparation; result: Awaited<ReturnType<typeof compact>> };
};

// Register in the router extension itself: the loader can give distinct
// extensions different module instances. No global stream registry or timers.
export function precompute(pi: ExtensionAPI, dir: string, trigger = forecast) {
  // Even a disabled pilot may have a prior prepared cut to carry forward.
  if (VERSION !== "1.10.0") return;
  pi.on("session_before_compact", e => carry(e.branchEntries, e.preparation));
  if (!mode(dir)) return;
  const file = join(dir, "cuts.json");
  let enabled: ReturnType<typeof mode>, cuts: Cut[] = [], growth: Growth[] = [], stats = counts();
  let slot: Candidate | undefined, attempted = false, active = false;
  let start = 0, turn = 0, first = -1, replying: { cut: Cut; start: number } | undefined;
  let timing: { start: number; signal: AbortSignal; cut: Cut; expected: number } | undefined;
  const save = () => {
    const temp = `${file}.${randomUUID()}`;
    try {
      if (!mode(dir)) return;
      writeFileSync(temp, JSON.stringify(cuts) + "\n", {mode: 0o600, flag: "wx"});
      renameSync(temp, file);
    } catch { try { unlinkSync(temp); } catch { /* telemetry cannot fail a turn */ } }
  };
  function discard() {
    const current = slot;
    slot = undefined; // a late success can never fill a replacement slot
    if (current) { current.abort.abort(); stats.waste = stats.started; }
  }
  function reset() {
    active = false;
    discard();
    growth = [];
    replying = undefined;
  }
  pi.on("session_start", (_, ctx) => {
    enabled = undefined;
    if (ctx.mode !== "rpc" || !ctx.sessionManager.getSessionFile() || ctx.sessionManager.getHeader()?.parentSession) return;
    enabled = mode(dir);
    if (enabled) cuts = load(file);
  });
  pi.on("agent_start", () => {
    discard();
    if (enabled) enabled = mode(dir);
    active = !!enabled;
    start = performance.now();
    growth = [];
  });
  pi.on("agent_end", () => { active = false; if (!slot?.ready) discard(); });
  pi.on("agent_settled", reset);
  function leave() { reset(); enabled = undefined; timing = undefined; }
  pi.on("session_shutdown", leave);
  pi.on("session_before_tree", reset);
  pi.on("session_before_switch", leave);
  pi.on("session_before_fork", leave);
  pi.on("model_select", reset);
  pi.on("thinking_level_select", reset);
  pi.on("input", () => { discard(); growth = []; });

  async function run(c: Candidate, ctx: ExtensionContext, branch: SessionEntry[]) {
    const p = await prepare(branch, c.settings);
    // Mirror filterRetired on the summary request only, not the exact
    // projection snapshot or Pi's foreground preparation.
    const { currentCall } = await import("./execution.ts");
    if (!p || !active || slot !== c || c.signal.aborted || ctx.hasPendingMessages()) return;
    const model = ctx.model;
    if (!model || scope(ctx) !== c.scope || ctx.sessionManager.getLeafId() !== c.leaf) return;
    const remaining = model.contextWindow - c.settings.reserveTokens - p.tokensBefore;
    const tail = tailSize(branch, p.firstKeptEntryId);
    if (remaining <= 0 || remaining + tail > 2 * c.settings.keepRecentTokens) return;
    const then = performance.now();
    let ok = false;
    const input = {...p, messagesToSummarize: p.messagesToSummarize.map(currentCall)};
    const result = await compact(input, model, undefined, undefined, undefined, c.signal, ctx.thinkingLevel,
      (m, context, options) => {
        // Preparation can outlive the opt-in. Stop before even a credential lookup.
        if (!active || slot !== c || c.signal.aborted || mode(dir) !== "pilot") throw new Error("Preparation cancelled");
        stats.started++;
        const stream = ctx.modelRegistry.streamSimple({...m, baseUrl: "qq-no-refresh:" + m.baseUrl}, context, options);
        void stream.result().then(r => {
          ok = r.stopReason === "stop" && r.content.some(b => b.type === "text" && b.text.trim());
        }, () => {});
        return stream;
      });
    if (slot !== c || !active || c.signal.aborted || !ok || !result.summary.trim() || !result.details) return;
    stats.ready++;
    stats.prepareMs = elapsed(then);
    c.ready = { prefix: p, result };
  }
  pi.on("turn_start", (_, ctx) => {
    if (!active) return;
    turn = performance.now();
    first = -1;
    if (enabled !== "pilot" || attempted || !growth.length || !ctx.signal || ctx.signal.aborted ||
        !pinned(ctx) || ctx.hasPendingMessages()) return;
    const settings = SettingsManager.inMemory({compaction: pi.getSettings().compaction}).getCompactionSettings(ctx.model);
    if (!ctx.model || !settings.enabled || !trigger(cuts, growth, ctx.model.contextWindow, settings) || mode(dir) !== "pilot") return;
    const abort = new AbortController();
    const c: Candidate = { run: ctx.signal, abort, signal: AbortSignal.any([ctx.signal, abort.signal]), settings,
      leaf: ctx.sessionManager.getLeafId()!, depth: 0, scope: scope(ctx) };
    attempted = true;
    slot = c;
    setImmediate(async () => {
      try {
        if (slot !== c || c.signal.aborted || !active) return;
        const branch = ctx.sessionManager.getBranch();
        if (branch.at(-1)?.id !== c.leaf) return;
        c.depth = branch.length;
        await run(c, ctx, branch);
      } catch { /* No retry: leave Pi's ordinary compaction available. */ }
      finally { if (slot === c && !c.ready) discard(); }
    });
  });
  function response() {
    if (first < 0) first = elapsed(turn);
    if (replying) {
      replying.cut.replyMs = elapsed(replying.start);
      replying = undefined;
      save();
    }
  }
  pi.on("message_update", ({ assistantMessageEvent: e }) => {
    if (active && (e.type === "text_delta" || e.type === "toolcall_end")) response();
  });
  pi.on("turn_end", e => {
    if (!active) return;
    if (e.outcome !== "completed" || e.message.role !== "assistant" || e.entries.length) return reset();
    if (e.message.content.some(c => c.type === "text" || c.type === "toolCall")) response();
    const n = calculateContextTokens(e.message.usage);
    if (n > 0) growth = [...growth, [elapsed(start), n + e.toolResults.reduce((sum, m) => sum + estimateTokens(m), 0), first] as Growth].slice(-8);
  });
  pi.on("session_before_compact", (e, ctx) => {
    const { preparation: p, branchEntries: branch } = e;
    const c = slot, then = performance.now();
    try {
      if (!enabled || !pinned(ctx) || e.reason !== "threshold" || e.willRetry || e.customInstructions !== undefined) return;
      if (e.signal.aborted || ctx.signal?.aborted || c?.run.aborted) return c ? {cancel: true} : undefined;
      const window = ctx.model!.contextWindow;
      const cut: Cut = { at: Date.now(), window, reserve: p.settings.reserveTokens, keep: p.settings.keepRecentTokens,
        tokens: p.tokensBefore, growth, streams: 0, nativeMs: 0, cutMs: 0, replyMs: -1, hit: 0, ...stats };
      timing = { start: then, signal: e.signal, cut, expected: p.isSplitTurn && p.messagesToSummarize.length ? 2 : 1 };
      if (!c?.ready || c.signal.aborted || ctx.hasPendingMessages() || !isDeepStrictEqual(c.settings, p.settings) ||
          mode(dir) !== "pilot" || scope(ctx) !== c.scope || branch[c.depth-1]?.id !== c.leaf ||
          branch.at(-1)?.id !== ctx.sessionManager.getLeafId() || branch.slice(c.depth).some(x =>
            x.type === "context_edit" || x.type === "compaction" || x.type === "branch_summary" ||
            x.type === "model_change" || x.type === "thinking_level_change" ||
            (x.type === "message" && (x.message.role === "system" || x.message.role === "user")))) return;
      const { prefix, result } = c.ready;
      if (p.previousSummary !== prefix.previousSummary ||
          !isDeepStrictEqual(prefix.messagesToSummarize, p.messagesToSummarize.slice(0, prefix.messagesToSummarize.length))) return;
      const tail = tailSize(branch, result.firstKeptEntryId, result.summary, window - cut.reserve);
      if (tail > 2 * cut.keep) return;
      stats.tail = tail;
      slot = undefined;
      return {compaction: {...result, tokensBefore: p.tokensBefore, details: {...result.details as object, qqPrepared: 1}}};
    } finally { discard(); }
  });
  pi.on("session_compact_failed", () => { timing = undefined; });
  pi.on("session_compact", e => {
    attempted = false;
    growth = [];
    const t = timing;
    timing = undefined;
    if (!t || t.signal.aborted) return;
    const {cut} = t;
    Object.assign(cut, stats);
    stats = counts();
    cut.cutMs = elapsed(t.start);
    cut.hit = Number(e.fromExtension);
    if (!cut.hit && cut.streams !== t.expected) cut.nativeMs = -1;
    cuts = [...cuts, cut].slice(-12);
    replying = t;
    save();
  });
  // Native compaction can use two sequential streams. Never attribute a call
  // by prompt text, clock overlap, effort or cache configuration.
  return (signal?: AbortSignal) => {
    if (signal && signal === slot?.signal) return {peek: true};
    const t = timing;
    if (!signal || signal !== t?.signal) return;
    const at = performance.now();
    return {finish(ok: boolean) {
      t.cut.streams++;
      t.cut.nativeMs = ok && t.cut.nativeMs >= 0 ? t.cut.nativeMs + elapsed(at) : -1;
    }};
  };
}
