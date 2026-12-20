// Request-only projection for the named Pi launcher. Pi 1.10 builds a new
// request copy even when a tool loop or compaction skips before_agent_start.
import { closeSync, constants, fstatSync, openSync, readFileSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { directionRule } from "./execution.ts";
import { instance, requireOk, route, thread, type Grant } from "./handoff.ts";

const selectors = ["project", "domain", "phase", "role", "workType"] as const;
const text = (s: unknown): s is string => typeof s === "string" && !!s && s.trim() === s;
const object = (v: unknown) => v !== null && typeof v === "object" && !Array.isArray(v);

function bundle(home: string) {
  const file = join(home, "workflow-support", "instructions.json");
  if (realpathSync(file) !== file) return;
  const fd = openSync(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const info = fstatSync(fd);
    if (!info.isFile() || info.uid !== process.getuid?.() || info.nlink !== 1 || (info.mode & 0o077)) return;
    return JSON.parse(new TextDecoder("utf-8", {fatal:true}).decode(readFileSync(fd)));
  } finally { closeSync(fd); }
}

function nativeContext(home: string, ctx: ExtensionContext, grant?: Grant) {
  const {project} = route(ctx);
  const actor = thread(), source = grant?.thread ?? actor;
  // T3 owns pilot bindings, supported providers and restricted sessions.
  // Never guess their domain from a title, workspace or project default.
  requireOk(ctx.mode === "rpc" && !source.startsWith("wf-pilot-"));
  const db = new DatabaseSync(join(home, "userdata/statev2.sqlite"), {readOnly:true});
  try {
    const rows = db.prepare(`SELECT json_extract(t.payload_json,'$.interactionMode') AS mode
      FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
        ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
      WHERE t.thread_id=? AND t.project_id=? AND t.provider_instance_id=? AND t.runtime_mode='full-access'
        AND t.deleted_at IS NULL AND t.archived_at IS NULL AND p.owner_node_id IS NULL AND p.driver='pi'
        AND p.provider_instance_id=t.provider_instance_id
        AND json_extract(p.payload_json,'$.nativeThreadRef.driver')='pi'
        AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
        AND json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?
        AND json_extract(t.payload_json,'$.settledAt') IS NULL
        AND CASE WHEN ? IS NULL THEN
          coalesce(json_extract(t.payload_json,'$.lineage.relationshipToParent'), 'fork')='fork'
          ELSE json_extract(t.payload_json,'$.lineage.parentThreadId')=?
          AND json_extract(t.payload_json,'$.lineage.relationshipToParent')='subagent' END
        AND json_extract(t.payload_json,'$.delegatedFrom') IS NULL LIMIT 2`)
      .all(actor, project, instance, ctx.sessionManager.getSessionFile() ?? "", grant?.thread ?? null, grant?.thread ?? null);
    requireOk(rows.length === 1);
    const phase = !grant && rows[0].mode === "plan" ? "planning" : "delivery";
    // Only an already claimed child can supply a role. Old signed parents
    // recorded the scope before T3 could persist the structured assignment.
    const role = !grant ? "architect" : grant.role ?? (grant.inspection === "review" ? "review" :
      grant.inspection ? "research" : "implementation");
    return {project, source, phase, role, workType:grant?.workType};
  } finally { db.close(); }
}

function selected(home: string, data: ReturnType<typeof bundle>, ctx: ExtensionContext, grant?: Grant) {
  if (!data || data.version !== 1 || !object(data.projects) || !object(data.documents) ||
      !Array.isArray(data.rules) || !Object.hasOwn(data.projects, process.env.QQ_PI_PROJECT_ID!)) return;
  const native = nativeContext(home, ctx, grant);
  const project = data.projects[native.project];
  requireOk(object(project) && (project.threads === undefined || object(project.threads)));
  const source = Object.hasOwn(project.threads ?? {}, thread()) ? thread() : native.source;
  const domain = project.threads && Object.hasOwn(project.threads, source)
    ? project.threads[source] : project.domain ?? "General";
  requireOk(text(domain));
  const context = {...native, domain};
  const ids = new Set<string>(), methods = new Set<string>();
  for (const rule of data.rules) {
    requireOk(object(rule) && Object.keys(rule).every(k => k === "documents" ||
      (selectors.some(s => s === k) && text(rule[k]))) && Array.isArray(rule.documents));
    if ((rule.project !== undefined && rule.project !== native.project) ||
        (rule.domain !== undefined && rule.domain !== domain)) continue;
    if (rule.workType && rule.role !== "architect" && (!rule.phase || rule.phase === "delivery"))
      methods.add(rule.workType);
    if (selectors.some(k => rule[k] !== undefined && rule[k] !== context[k])) continue;
    for (const id of rule.documents) {
      requireOk(text(id) && Object.hasOwn(data.documents, id) && text(data.documents[id]));
      ids.add(id);
    }
  }
  const docs = [...ids].map(id => data.documents[id] as string);
  if (!grant && methods.size) docs.push("Available execute workType values: " + JSON.stringify([...methods]));
  return docs;
}

// Pi folds a forced system prompt AFTER context_with_system. Edit only
// the serialized request, before the fork and audio hooks bind its array.
// The selected Astra route uses string developer messages in Responses.
export function instructionDelivery(pi: ExtensionAPI, claim?: (ctx: ExtensionContext) => Grant | undefined,
    registered?: string) {
  pi.on("before_provider_request", ({payload}, ctx) => {
    const p = payload as {prompt_cache_key?: string; input?: {role?: string; content?: unknown}[]};
    const input = p?.input;
    if (!Array.isArray(input) || p.prompt_cache_key !== ctx.sessionManager.getSessionId()) return;
    try {
      const home = process.env.T3CODE_HOME || join(homedir(), ".t3");
      const data = bundle(home);
      if (!data) return;
      const grant = claim?.(ctx);
      if (claim && (!grant || grant.inbox)) return;
      const docs = selected(home, data, ctx, grant);
      if (!docs || (!docs.length && !registered)) return;
      // Match only the private role suffix. Never inspect quoted dialogue,
      // findings or tool output to decide whether guidance is already present.
      const marker = grant ? directionRule : "# Pi controls";
      const index = input.findIndex(m => m.role === "developer" &&
        typeof m.content === "string" && m.content.includes(marker));
      if (index < 0) return;
      const target = input[index];
      let content = target.content as string;
      if (registered) {
        const start = content.lastIndexOf("\n\n" + registered);
        if (start < 0) return;
        content = content.slice(0,start) + content.slice(start + 2 + registered.length);
      }
      const prompt = input.flatMap((m,i) => m.role === "developer" && typeof m.content === "string"
        ? [i === index ? content : m.content] : []).join("\n\n");
      const missing = docs.filter(body => !prompt.includes(body));
      if (missing.length) content += "\n\n" + missing.join("\n\n");
      return {...p, input:input.with(index, {...target, content})};
    } catch {
      // Absent, untrusted or incompatible input must never expose a different
      // seat, its private source, or a partial selection. Retain legacy policy.
    }
  });
}
