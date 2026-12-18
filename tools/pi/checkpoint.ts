// One lazy, inherited-only checkpoint for a small wave of parallel readers.
// No cache index, service, or new authority. Losing any sidecar costs only reuse.
import { existsSync, readdirSync, watch } from "node:fs";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { convertToLlm, generateSummaryWithUsage, serializeConversation, VERSION,
  type ExtensionAPI, type ExtensionContext, type SessionBeforeCompactEvent } from "@earendil-works/pi-coding-agent";
import { currentCall } from "./execution.ts";
import { Handoff, hash, projection, requireOk, type Grant, type Snapshot } from "./handoff.ts";

// The parent already serializes dispatches. A new branch, projection edit,
// parent cut, process restart or a sealed wave starts a fresh group.
export function readerWave() {
  let root: Handoff | undefined, system: string | undefined, latest: string | undefined;
  const members = new Set<string>();
  return (store: Handoff, jobs: Map<string, Grant>, ctx: ExtensionContext, baseSystem: string, call: string) => {
    const branch = ctx.sessionManager.getBranch();
    const boundary = branch.findLastIndex(e => e.type === "compaction" || e.type === "context_edit" || e.type === "branch_summary");
    const continues = branch.findLastIndex(e => e.id === latest) > boundary && [...members].some(id => jobs.has(id));
    if (!root || !continues || system !== baseSystem || members.size >= 6 || existsSync(join(root.dir, "plan"))) {
      root = store;
      system = baseSystem;
      members.clear();
    }
    latest = call;
    members.add(store.id);
    store.save("wave", root.id);
  };
}

type Cut = { key: string; end: number; tokens: number };
type Reader = { scope: string; cuts: Cut[] };
type Plan = Cut & { producer: string; revision: number; scope: string; settings: string };

// Hash the actual ordered messages, but score only text Pi serializes (no
// hidden reasoning, truncated tool output). Never split a call/result set.
export function prefixes(history: Snapshot["history"]) {
  const cuts: Cut[] = [];
  let key = "", chars = 0, open = 0;
  for (const [i, m] of history.entries()) {
    key = hash(key + JSON.stringify(m));
    const text = serializeConversation([m]);
    if (text) chars += text.length + (chars ? 2 : 0);
    if (m.role === "assistant") open += m.content.filter(c => c.type === "toolCall").length;
    if (m.role === "toolResult") open--;
    if (!open && chars) cuts.push({ key, end: i + 1, tokens: Math.ceil(chars / 4) });
  }
  return cuts;
}

export function choose(readers: Cut[][], floor: number) {
  const counts = new Map<string, number>();
  let best: Cut | undefined, high = 0;
  for (const cuts of readers) for (const cut of cuts) {
    const others = counts.get(cut.key) ?? 0;
    counts.set(cut.key, others + 1);
    const score = cut.tokens * others;
    if (!others || score < floor || score < high) continue;
    if (best && score === high && (cut.end < best.end || (cut.end === best.end && cut.key >= best.key))) continue;
    best = cut;
    high = score;
  }
  return best;
}

function active(id: string, revision?: number) {
  const store = new Handoff(id);
  store.current();
  requireOk(revision === undefined || revision === store.revision());
  const grant = store.read<Grant>("grant"), task = projection(grant);
  requireOk(grant.request === id && grant.inspection && !task.stopped &&
    ((task.open && task.status === "running" && task.childStatus === "running") ||
      (revision !== undefined && task.status === "completed" && task.childStatus === "completed")));
}

// Watch only while a cut is in progress. A crashed writer leaves no partial
// value and no lock to break. Timeout, cancellation or I/O error => native cut.
async function wait(writer: Handoff, name: string, signal: AbortSignal) {
  const ready = () => existsSync(join(writer.dir, name)) || existsSync(join(writer.dir, "revoked"));
  if (ready() || signal.aborted) return;
  await new Promise<void>(resolve => {
    const watcher = watch(writer.dir, () => { if (ready()) finish(); });
    function finish() {
      watcher.close();
      signal.removeEventListener("abort", finish);
      resolve();
    }
    watcher.on("error", () => finish());
    signal.addEventListener("abort", finish, { once: true });
    if (ready() || signal.aborted) finish();
  });
}

export function joinWave(store: Handoff, snapshot: Snapshot, ctx: ExtensionContext, guidance?: string) {
  const root = new Handoff(store.read<string>("wave"));
  const scopeOf = (context: ExtensionContext) => hash(JSON.stringify([VERSION, snapshot.thread, snapshot.refs.parent,
    snapshot.refs.parentFile, snapshot.project, snapshot.cwd, guidance, snapshot.model, snapshot.effort, context.model]));
  const scope = scopeOf(ctx);
  const history = convertToLlm(snapshot.history.map(currentCall)).filter(m => m.role !== "system");
  const cuts = prefixes(history);
  root.publish(`prefix-${store.id}`, { scope, cuts });
  return async (pi: ExtensionAPI, event: SessionBeforeCompactEvent, current: ExtensionContext, check: () => void) => {
    const { preparation: p } = event;
    if (event.reason === "manual" || event.customInstructions !== undefined || p.previousSummary !== undefined ||
        event.signal.aborted || scopeOf(current) !== scope || !isDeepStrictEqual(history, p.messagesToSummarize.slice(0, history.length))) return;
    check();
    const settings = JSON.stringify(p.settings);
    let producer = false;
    if (!existsSync(join(root.dir, "plan"))) {
      const readers: Cut[][] = [];
      for (const name of readdirSync(root.dir).filter(name => name.startsWith("prefix-"))) {
        try {
          const reader = root.read<Reader>(name);
          if (reader.scope !== scope) continue;
          active(name.slice(7));
          readers.push(reader.cuts);
        } catch { /* not an eligible sibling */ }
      }
      const best = choose(readers, p.settings.keepRecentTokens);
      if (!best || !cuts.some(c => c.key === best.key)) return;
      producer = root.publish("plan", { ...best, scope, producer: store.id, revision: store.revision(), settings });
    }
    const { tag, value: plan } = root.readSigned<Plan>("plan");
    if (plan.scope !== scope || settings !== plan.settings || !cuts.some(c => c.end === plan.end && c.key === plan.key)) return;
    // At most one Pi 1.10 default HTTP idle budget for this optional work.
    // A guard against abandonment, never a trigger or savings threshold.
    const signal = AbortSignal.any([event.signal, AbortSignal.timeout(300_000)]);
    const writer = new Handoff(plan.producer), name = `summary-${tag}`;
    if (producer) {
      try {
        const model = current.model!;
        const { text, usage } = await generateSummaryWithUsage(history.slice(0, plan.end), model,
          undefined, undefined, undefined, signal, undefined, undefined, current.thinkingLevel,
          (m, c, o) => current.modelRegistry.streamSimple(m, c, o));
        check();
        requireOk(!signal.aborted && text.trim());
        pi.appendUsage({ kind: "shared-compaction", provider: model.provider, model: model.id, usage });
        writer.publish(name, text);
      } catch { writer.publish(name, null); }
    } else if (!existsSync(join(writer.dir, name))) {
      active(plan.producer, plan.revision);
      await wait(writer, name, signal);
    }
    const text = writer.read<string | null>(name);
    if (!text || signal.aborted) return;
    active(plan.producer, plan.revision);
    check();
    // Pi's split path preserves previousSummary verbatim when history is
    // empty. Summarize the unshared suffix and older local work together;
    // keep Pi's own cut, file tracking, recent pairs and commit/cancel path.
    const tail = [...p.messagesToSummarize.slice(plan.end), ...p.turnPrefixMessages];
    if (tail.length) Object.assign(p, { previousSummary: text, isSplitTurn: true, turnPrefixMessages: tail, messagesToSummarize: [] });
  };
}
