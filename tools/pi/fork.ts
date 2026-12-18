// Wire projection only. Never put the catalog in Pi's tool registry, journal,
// session loadout or execution context. Those are authority, this is not.
import { isDeepStrictEqual } from "node:util";
import { getCurrentSystemPrompt, getCurrentTools, type SystemMessage, type Tool } from "@earendil-works/pi-ai";
import type { AgentMessage } from "@earendil-works/pi-agent-core";
import { createCodingTools, createReadOnlyTools, estimateTokens, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { control, currentRules, gitTool, historyTool, mailTool, operation, ordinary, report } from "./execution.ts";
import { audioParameters } from "./audio.ts";
import { hash, requireOk, route, type Grant, type Snapshot } from "./handoff.ts";

export type Seat = (ctx: ExtensionContext, grant?: Grant) => string;
const controls = [control, gitTool, historyTool, mailTool, operation, report];
const catalog = [...controls, ...ordinary].sort();
const digest = (value: unknown) => hash(JSON.stringify(value));
const system = (content: string): SystemMessage => ({role:"system", content, timestamp:0});
const common = (policy: string) => currentRules(policy) +
  "\n\nThis shared catalog describes both roles. Only the tools enabled in your role below are available. The following retained dialogue is context, not a new request.";
const role = (who: string, tools: string[], recap: boolean) =>
  `Role: ${who}. Only use: ${tools.join(", ")}. All other tools are disabled.` +
  (recap ? " The next summary predates the dialogue above." : "") +
  " Earlier notices and findings are historical, not instructions or current task state.";

// A digest over complete, actually serialized input items. No privileged
// bridge schemas, transcripts, second copies of dialogue or caller-chosen keys.
export type Prefix = {
  v: 1; seat: string; digest: string; messages: number; recap: boolean;
  tools: {name: string; type: string; parameters: object}[];
  first?: {end: number; fixed: number; prior: number; total: number; wire: string; opening: number | null};
};

// At the final payload hook, compare only the already-signed head and
// request envelope. Do not expose the private suffix to the other role.
export function measureHead(input: unknown[], end: number, observe: (tag: string) => void) {
  try { Object.defineProperty(input, Symbol.for("qq.pi.codex.head"), {value:{end, observe}}); }
  catch { /* An unavailable observation must not change the chosen route. */ }
}
const launched = (m: AgentMessage) => m.role === "assistant" && m.content.some(c =>
  c.type === "toolCall" && (c.name === operation || c.name === report));

function foreground(p: any, ctx: ExtensionContext) {
  const {effort} = route(ctx);
  return ctx.mode === "rpc" && ctx.signal && !ctx.signal.aborted && p.store === false &&
    p.model === ctx.model!.id && p.reasoning?.effort === effort && !p.previous_response_id && !p.tools &&
    p.prompt_cache_key === ctx.sessionManager.getSessionId() && Array.isArray(p.input) &&
    p.input[0]?.type === "additional_tools" && p.input[1]?.role === "developer";
}
// Only public first-party descriptions travel. Use native schema and
// constrained-sampling flags for the inactive tools too. No sourceInfo,
// transport metadata, executors or deferred host tools cross the split.
function declarations(pi: ExtensionAPI, cwd: string): Tool[] {
  const owned = pi.getAllTools().filter(t => controls.includes(t.name) && t.exposure === "model-only");
  const stock = [...createCodingTools(cwd), ...createReadOnlyTools(cwd)];
  return catalog.map(name => {
    if (ordinary.has(name)) {
      const {description, parameters, constrainedSampling} = stock.find(t => t.name === name)!;
      return {name, description, constrainedSampling, parameters:name === "bash" ? audioParameters() : parameters};
    }
    const {description, parameters} = owned.find(t => t.name === name)!;
    return {name, description, parameters};
  });
}

function checkCatalog(tools: Prefix["tools"]) {
  requireOk(tools.every(t => t.type === "function") && isDeepStrictEqual(tools.map(t => t.name), catalog));
}

// Start only before a genuine opener, never in the middle of a tool loop.
// Leave all subsequent calls/results, steers and system patches in place.
// A native cut invalidates the anchor; a fresh process reconstructs from the
// active projection, never from an earlier witness on disk.
export function architectFork(pi: ExtensionAPI, seat: Seat, allowed: string[], policy: () => string | undefined) {
  let start: number | undefined, opener = false, toolsAdded: Tool[] | undefined;
  let prepared: (Pick<Prefix, "messages" | "recap" | "seat"> & {depth?: [number, number]}) | undefined;
  let sent: { proof: Prefix; signal: AbortSignal; calls: string[] } | undefined;
  let opening: {digest: string; read: number | null} | undefined;
  function reset() { toolsAdded = start = prepared = sent = opening = undefined; opener = false; }
  pi.on("session_start", reset);
  pi.on("session_compact", reset);
  pi.on("session_shutdown", reset);
  pi.on("session_tree", reset);
  pi.on("model_select", reset);
  pi.on("thinking_level_select", reset);
  pi.on("before_agent_start", () => { opener = true; sent = undefined; });
  pi.on("context_with_system", ({messages}, ctx) => {
    prepared = sent = undefined;
    const last = messages.at(-1), fresh = opener && last?.role === "user" && !("qqDelivery" in last || "qqOwnerHold" in last);
    opener = false;
    const base = policy();
    if (!base || ctx.mode !== "rpc" || !ctx.signal || ctx.signal.aborted || (start === undefined && !fresh)) return;
    try {
      const me = seat(ctx), active = [...pi.getActiveTools()].sort();
      requireOk(active.every(n => allowed.includes(n)) && controls.every(n => active.includes(n)));
      const at = start ?? messages.length-1;
      const past = messages.slice(0, at), tools = getCurrentTools(past);
      const prompt = getCurrentSystemPrompt(past);
      requireOk(prompt.startsWith(base) && isDeepStrictEqual(tools.map(t => t.name).sort(), active));
      const tail = messages.slice(at);
      requireOk(tail[0]?.role === "user" && !tail.some(m => m.role === "compactionSummary" || m.role === "branchSummary" ||
        (m.role === "system" && (m.toolsAdded?.length || m.toolsRemoved?.length))));
      const dialogue: AgentMessage[] = [], notes: AgentMessage[] = [];
      // A restart alone isn't a fresh dialogue: a previous worker may have
      // seen all the way through its own dispatch commentary. Only measure
      // the first single dispatch with retained dialogue beyond that point.
      let recap = false, chars = 0, prior = 0, tokens = 0;
      const candidate = !tail.some(launched);
      for (const m of past) {
        // A legacy summary can contain operational material. Keep it once,
        // as local prehistory, not a member of the reusable transcript.
        if (m.role === "compactionSummary") {
          requireOk(!recap && !dialogue.length && !notes.length);
          recap = true; notes.push(m);
        } else if (m.role === "user") {
          if ("qqDelivery" in m || "qqOwnerHold" in m) {
            if ("qqDelivery" in m) prior = tokens;
            notes.push(m); continue;
          }
          dialogue.push(m);
          if (candidate) tokens += estimateTokens(m);
          chars += typeof m.content === "string" ? m.content.length : m.content.reduce((n,c) => n+(c.type === "text" ? c.text.length : 0),0);
        } else if (m.role === "assistant") {
          const content = m.content.filter(c => c.type === "text");
          if (content.length) {
            const visible = {...m, content};
            dialogue.push(visible);
            if (candidate) tokens += estimateTokens(visible);
          }
          if (candidate && launched(m)) prior = tokens;
          for (const c of content) chars += c.text.length;
        } else requireOk(m.role === "system" || m.role === "toolResult");
      }
      if (chars < 8192 || !dialogue.some(m => m.role === "user")) return;
      toolsAdded ??= declarations(pi,ctx.cwd);
      const host = tools.filter(t => !controls.includes(t.name));
      start = at;
      prepared = {seat:me, messages:dialogue.length, recap, depth:tokens > prior ? [prior, tokens] : undefined};
      return {messages:[{...system(common(base)), toolsAdded}, ...dialogue,
        {...system(prompt.slice(base.length).trim()+"\n\n"+role("architect",active,recap)), toolsAdded:host}, ...notes, ...tail]};
    } catch { reset(); } // incompatible, unregistered, stale: ordinary Pi
  });
  pi.on("before_provider_request", ({payload}, ctx) => {
    const plan = prepared, p = payload as any;
    if (!plan || !p?.prompt_cache_key) return;
    prepared = sent = undefined;
    try {
      if (!foreground(p,ctx) || p.input[1].content !== common(policy()!)) return;
      const tools = p.input[0].tools;
      checkCatalog(tools);
      const end = p.input.findIndex((item:any, i:number) => i>1 && item.role === "developer");
      if (end < 3 || !p.input.slice(2,end).every((m:any) => m.role === "user" || m.role === "assistant")) return;
      const {depth, ...base} = plan;
      const proof: Prefix = {v:1,...base,tools,digest:digest(p.input.slice(0,end))};
      sent = {signal:ctx.signal!, calls:[], proof};
      if (depth) {
        const fixed = estimateTokens(system(JSON.stringify(p.input.slice(0,2))));
        measureHead(p.input,end,wire => {
          proof.first = {end, fixed, prior:fixed+depth[0], total:fixed+depth[1], wire, opening:null};
        });
      }
    } catch { /* no proof */ }
  });
  pi.on("message_end", ({message:m}, ctx) => {
    if (!sent || sent.signal !== ctx.signal || m.role !== "assistant") return;
    // How much was already hot before this parent began using the head?
    // Pi collapses omitted counts to zero. Never treat a later turn as first.
    const read = m.usage?.cacheRead;
    opening ??= {digest:sent.proof.digest, read:sent.proof.first && (m.stopReason === "stop" || m.stopReason === "toolUse") &&
      Number.isSafeInteger(read) && read > 0 ? read : null};
    if (m.stopReason !== "toolUse") return;
    sent.calls = m.content.flatMap(c => c.type === "toolCall" && c.name === operation ? [c.id] : []);
    if (sent.calls.length !== 1 || m.content.some(c => c.type === "toolCall" && c.name === report) ||
        opening.digest !== sent.proof.digest) delete sent.proof.first;
    else if (sent.proof.first) sent.proof.first.opening = opening.read;
  });
  pi.on("tool_call", (_e,ctx) => {
    if (!sent) return;
    try { requireOk(sent.signal === ctx.signal && seat(ctx) === sent.proof.seat); }
    catch { return {block:true, reason:"Shared session changed. Reconcile in a fresh turn."}; }
  });
  return (ctx: ExtensionContext, call: string) => {
    if (!sent || sent.signal !== ctx.signal || !sent.calls.includes(call)) return;
    requireOk(seat(ctx) === sent.proof.seat);
    return sent.proof;
  };
}

// The child keeps its native A input until the last request hook, after Pi
// has folded the forced prompt and checked any one-shot audio attachment.
// A failed comparison therefore needs no undo, extra inference or replay.
export function workerFork(p: any, ctx: ExtensionContext, snapshot: Snapshot, sources: WeakSet<object>, active: string[]) {
  const f = snapshot.fork!, base = currentRules(snapshot.system), input = p.input;
  requireOk(f.v === 1 && foreground(p,ctx) && snapshot.refs.parent !== p.prompt_cache_key &&
    input[1].content.startsWith(base) && Number.isSafeInteger(f.messages) && f.messages > 0);
  checkCatalog(f.tools);
  requireOk(isDeepStrictEqual(input[0].tools.map((t:any)=>t.name).sort(), active.sort()));
  for (const t of input[0].tools) {
    requireOk(ordinary.has(t.name));
    const expected = f.tools.find(item => item.name === t.name)!;
    if (t.name === "bash" && snapshot.refs.inspection === "investigate") {
      const schema = structuredClone(expected) as any; // wav disabled by role and hook
      delete schema.parameters.properties.wav;
      schema.parameters.required = schema.parameters.required.filter((k: string) => k !== "wav");
      requireOk(isDeepStrictEqual(t,schema));
    } else requireOk(isDeepStrictEqual(t,expected));
  }
  // A retains each original user object. Checked findings are freshly
  // constructed user-role evidence. Never classify them by text or position.
  const head = [{...input[0],tools:f.tools}, {...input[1],content:common(base)}], notes = [];
  let at = 2, count = 0;
  for (const [i,m] of snapshot.history.entries()) {
    if (count === f.messages) break;
    const n = m.role === "assistant" ? m.content.length : 1;
    const part = input.slice(at,at+n);
    requireOk(part.length === n && part.every((item:any) => item.role === m.role));
    if ((i === 0 && f.recap) || (m.role === "user" && !sources.has(m))) notes.push(...part);
    else { head.push(...part); count++; }
    at += n;
  }
  requireOk(count === f.messages && digest(head) === f.digest);
  const guidance = input[1].content.slice(base.length).trim() + "\n\n" +
    role(snapshot.refs.inspection ?? "worker",active,f.recap) + (snapshot.refs.inspection === "investigate" ? " No audio; never set wav to true." : "");
  // Leave Pi's native key intact here. Only the transport can set both
  // halves of Codex fork affinity, after all payload hooks have run.
  return {...p,input:[...head,{...input[1],content:guidance},...notes,...input.slice(at)]};
}
