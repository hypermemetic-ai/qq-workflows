// A failed import must never leave an unrestricted bridge loaded. T3 still
// owns transport, validation and the permission hooks.
import { readFileSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { ExtensionAPI, ExtensionContext, Skill, ToolDefinition } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import controls, { cleanTopic, projectTopic, workHistory } from "./controls.ts";
import background, { internal, topicTools } from "./background.ts";
import worker from "./worker.ts";
import { instructionDelivery } from "./instructions.ts";
import { historyTool, mailTool, projectCheckout, projectName, sharedEffort, sharedSeat, threadRead, trustedWorkspace } from "./execution.ts";
import { hash, instance, model, requireOk, route, thread, topicRepository, type Grant } from "./handoff.ts";
import { mailbox, type Directory } from "./mail.ts";

const names = [
  "t3_thread_read", "request_secret",
  "pull_request_create", "pull_request_read", "pull_request_merge",
  "link_pull_request", "link_pull_requests", "watch_pull_request", "unwatch_pull_request",
  "ci_logs", "ci_rerun",
].map(name => "mcp__t3-code__" + name);

// The bridge sends the raw MCP result to T3 at tool_execution_end. Change
// only Pi's subsequent, newly finalized message, never a replayed prefix.
function workflowsHistory(pi: ExtensionAPI, tool: ToolDefinition<any, any>) {
  const {parameters} = tool;
  if (parameters.type !== "object" || !parameters.properties?.threadId || "fullDetail" in parameters.properties)
    return pi.registerTool({...tool, exposure:"model-only"});
  pi.registerTool({
    ...tool, exposure:"model-only",
    parameters: {...parameters, properties: {...parameters.properties,
      fullDetail: Type.Boolean({description:"Include full thread and run metadata."})}},
    async execute(call, {fullDetail, ...args}, ...rest) {
      const out = await tool.execute(call, args, ...rest);
      if (fullDetail || out.isError || out.details?.server !== "t3-code" || out.details.tool !== "t3_thread_read") return out;
      return {...out, details:{...out.details, compactFor:args.threadId}};
    },
  });
  pi.on("message_end", ({message:m}) => {
    if (m.role !== "toolResult" || m.toolName !== threadRead || !m.details || typeof m.details !== "object" ||
        !("compactFor" in m.details) || typeof m.details.compactFor !== "string") return;
    const {compactFor, ...details} = m.details;
    const [block] = m.content;
    if (!m.isError && m.content.length === 1 && block?.type === "text") {
      const text = compactPage(block.text, compactFor);
      if (text && text !== block.text)
        return {message:{...m, details:{...details, rawThreadRead:block.text}, content:[{type:"text", text}]}};
    }
    return {message:{...m, details}};
  });
}

function compactPage(raw: string, threadId: string) {
  let page;
  try {
    page = JSON.parse(raw);
    if (JSON.stringify(page) !== raw) return;
  } catch { return; }
  const t = page?.thread;
  if (t?.threadId !== threadId || typeof t.status !== "string" || typeof page.hasMore !== "boolean" ||
      (page.nextPosition !== null && !Number.isInteger(page.nextPosition)) || Object.keys(page).some(k =>
        !["thread","recentRuns","items","nextPosition","hasMore","earlierPosition","note"].includes(k)) ||
      !Array.isArray(page.recentRuns) || !Array.isArray(page.items)) return;
  // Keep all IDs verbatim. Only local items can inherit their source. Never
  // infer a sender from a message type, or parse the quoted text itself.
  for (const i of page.items) {
    if (typeof i?.itemId !== "string" || typeof i.sourceThreadId !== "string" || typeof i.status !== "string" ||
        typeof i.type !== "string" || !["local","synthetic","inherited"].includes(i.visibility) ||
        !Number.isInteger(i.position) || typeof i.textTruncated !== "boolean" ||
        (typeof i.text !== "string" && i.text !== null)) return;
    if (i.visibility === "local" && i.sourceThreadId === threadId) delete i.sourceThreadId;
    for (const k of ["messageId","createdBy","creationSource","title"]) if (i[k] === null) delete i[k];
  }
  for (const r of page.recentRuns) {
    if (typeof r?.runId !== "string" || typeof r.status !== "string") return;
    for (const k of ["providerInstanceId","model"]) if (r[k] === t[k]) delete r[k];
    if (r.executedModel === null) delete r.executedModel;
  }
  if (t.latestRunId === page.recentRuns[0]?.runId) delete t.latestRunId;
  for (const k of ["runtimeMode","interactionMode","worktreePath","branch","pinned","runCount","itemCount"]) delete t[k];
  for (const k of ["titleRegeneration","lastTitleRegeneration","parentThreadId","relationshipToParent",
    "settledAt","snoozedUntil"]) if (t[k] === null) delete t[k];
  return JSON.stringify(page);
}

// T3 handoffs list only some omitted IDs. Let a lead page its own local
// dialogue or reopen one item, never select a peer, child or linked host.
function projectHistory(pi: ExtensionAPI, read: ToolDefinition["execute"]) {
  pi.registerTool({
    name: threadRead, label: "thread history", exposure: "model-only",
    description: "This thread only. Find omitted items from afterPosition=-1, then nextPosition. Read by itemId; continue with textOffset=nextTextOffset.",
    parameters: Type.Object({
      threadId: Type.Optional(Type.String()), view: Type.Optional(Type.Literal("activity")),
      afterPosition: Type.Optional(Type.Integer({minimum:-1})), itemId: Type.Optional(Type.String({minLength:1})),
      textOffset: Type.Optional(Type.Integer({minimum:0})), maxCharsPerItem: Type.Optional(Type.Integer({minimum:1, maximum:4000})),
    }, {additionalProperties:false}),
    async execute(call, args, signal, _update, ctx) {
      const threadId = thread();
      if (!trustedWorkspace(ctx.cwd,ctx.sessionManager.getSessionFile() ?? "") || (args.threadId !== undefined && args.threadId !== threadId))
        throw Error("Only this conversation is available.");
      const cursor = args.itemId ? {itemId:args.itemId, textOffset:args.textOffset ?? 0} : {afterPosition:args.afterPosition ?? -1};
      const out = await read(call, {threadId, view:"activity", ...cursor, runLimit:1, limit:8,
        maxCharsPerItem:Math.min(args.maxCharsPerItem ?? 4000, args.itemId ? 4000 : 160)}, signal, undefined, ctx);
      const block = out.content[0];
      const page = !out.isError && block?.type === "text" && JSON.parse(block.text);
      if (page?.thread?.threadId !== threadId || page.thread.projectId !== process.env.QQ_PI_PROJECT_ID ||
          page.thread.providerInstanceId !== instance || !Array.isArray(page.items)) throw Error("Thread history unavailable.");
      const items = [];
      for (const row of page.items) {
        if (row.visibility !== "local" || row.sourceThreadId !== threadId ||
            !["user_message", "assistant_message", "command_execution"].includes(row.type)) continue;
        const {position, itemId, type, createdBy, creationSource, status, text, nextTextOffset} = row;
        if (!args.itemId || itemId === args.itemId)
          items.push({position, itemId, type, createdBy, creationSource, status, text, nextTextOffset});
      }
      const text = JSON.stringify({items, nextPosition:page.nextPosition, hasMore:page.hasMore});
      return {content:[{type:"text",text}], details:{}};
    },
  });
}

// Project decisions are scoped to this actor. Project them on the request,
// never into the history or system prompt copied into a signed child task.
function projectContext(pi: ExtensionAPI, guidance: string) {
  let skills: Skill[] = [];
  if (process.env.QQ_PI_MAIN) guidance += "\n\nFor direct main delivery, start with a clean index. Have execution stage and check the named changes. " +
    "After acceptance use git commit with subject and exact paths, then push the returned commit ID, each alone. " +
    "Reconcile uncertain delivery before retrying push for that same commit in the same run. Never recommit or force.";
  if (topicRepository) guidance += "\n\nFor PR delivery, start with clean tracked work at origin/main. " +
    "Have execution stage and verify only the intended paths. After acceptance use git commit with subject and exact paths. " +
    "Call pull_request_create alone with title and body. Read by number and inspect the change, checks and reviews. " +
    "Call pull_request_merge alone with number and full expectedHeadSha only when ready. " +
    "Stop on missing checked merge support; never push directly, bypass a hold or repeat an uncertain submission. " +
    "After a confirmed merge and deleted upstream, have execution fetch origin/main explicitly, verify the merged tree and clean tracked work, " +
    "switch to main and fast-forward only. Preserve unrelated files and verify tracking before the next change.";
  pi.on("before_agent_start", (e) => {
    skills = e.systemPromptOptions.skills.filter(s => !s.disableModelInvocation);
    const catalog = skills.map(s => `${s.name}: ${s.description}`).join("\n");
    return { systemPrompt: `${e.systemPrompt}\n\n${guidance}\n\nUse skill by name when relevant:\n${catalog}` };
  });
  // With no general read tool Pi doesn't advertise skills. Use only its
  // explicitly loaded catalog, never a path selected by the model.
  pi.registerTool({
    name: "skill", label: "skill", exposure: "model-only", description: "Read a listed skill by name.",
    parameters: Type.Object({name: Type.String()}, {additionalProperties: false}),
    async execute(_id, {name}, _signal, _update, ctx) {
      requireOk(trustedWorkspace(ctx.cwd,ctx.sessionManager.getSessionFile() ?? ""));
      const skill = skills.find(s => s.name === name);
      if (!skill) throw Error("Unknown skill.");
      return {content: [{type: "text", text: readFileSync(skill.filePath, "utf8")}], details: {}};
    }
  });
}

// Registry identities are durable. The active Pi session is authority to
// use an address, never part of the address itself. No titles or run history.
const workflows = "f222c9ae-9138-4e9e-aed8-ac655b6ee144";
export function bindMail(ctx: ExtensionContext): Directory {
  requireOk(!process.env.QQ_PI_REQUEST);
  return directory(ctx);
}

// A worker may confirm its signed parent's seat, never open that mailbox.
function prefixSeat(ctx: ExtensionContext, grant?: Grant) {
  requireOk(!projectName && process.env.QQ_PI_PROJECT_ID === workflows &&
    (grant ? process.env.QQ_PI_REQUEST === grant.request && grant.childThreadId === thread() : !process.env.QQ_PI_REQUEST));
  return directory(ctx, true, grant).me;
}

function directory(ctx: ExtensionContext, seatOnly = false, grant?: Grant): Directory {
  const home = join(homedir(), ".t3"), project = process.env.QQ_PI_PROJECT_ID, actor = grant?.thread ?? thread();
  requireOk(ctx.cwd === process.cwd() && project &&
    (process.env.T3CODE_HOME || home) === home && (!projectName || process.env.QQ_PI_REVIEW === "1"));
  const path = join(home, "workflow-support/registry.json"), stat = statSync(path);
  requireOk(realpathSync(path) === path && stat.isFile() && stat.uid === process.getuid?.() &&
    stat.nlink === 1 && !(stat.mode & 0o077));
  const { environmentId, inbox, seats, architectProfile: profile } = JSON.parse(readFileSync(path, "utf8").replace(/^\uFEFF/, ""));
  const local = readFileSync(join(home, "userdata/environment-id"), "utf8").trim();
  requireOk(local && environmentId === local);
  const file = grant?.parentFile ?? ctx.sessionManager.getSessionFile(), header = ctx.sessionManager.getHeader();
  requireOk(ctx.mode === "rpc" && route(ctx).project === project && header && !header.parentSession &&
    header.cwd === ctx.cwd && header.id === ctx.sessionManager.getSessionId() && file?.endsWith(`_${grant?.parent ?? header.id}.jsonl`));
  const db = new DatabaseSync(join(home, "userdata/statev2.sqlite"), { readOnly: true });
  try {
    const primary = db.prepare(`SELECT json_extract(p.payload_json,'$.nativeThreadRef.nativeId') AS file,
        json_extract(t.payload_json,'$.worktreePath') AS worktree, t.payload_json->'$.modelSelection' AS choice,
        (SELECT json_extract(value,'$.value') FROM json_each(t.payload_json,'$.modelSelection.options')
          WHERE json_extract(value,'$.id')='thinking') AS effort
      FROM orchestration_v2_projection_threads t JOIN orchestration_v2_projection_provider_threads p
        ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
        AND p.provider_thread_id=json_extract(t.payload_json,'$.activeProviderThreadId')
      JOIN projection_projects q ON q.project_id=t.project_id
      WHERE t.thread_id=? AND t.project_id=? AND t.runtime_mode='full-access' AND t.provider_instance_id=?
        AND q.workspace_root=? AND q.deleted_at IS NULL AND q.archived_at IS NULL
        AND json_extract(p.payload_json,'$.nativeThreadRef.driver')='pi'
        AND json_extract(t.payload_json,'$.id')=t.thread_id AND json_extract(t.payload_json,'$.projectId')=t.project_id
        AND t.deleted_at IS NULL AND t.archived_at IS NULL AND p.driver='pi' AND p.owner_node_id IS NULL
        AND p.provider_instance_id=t.provider_instance_id AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
        AND json_extract(t.payload_json,'$.modelSelection.instanceId')=t.provider_instance_id
        AND json_extract(t.payload_json,'$.modelSelection.model')=? AND json_extract(t.payload_json,'$.settledAt') IS NULL
        AND json_extract(t.payload_json,'$.lineage.relationshipToParent') IS NULL
        AND json_extract(t.payload_json,'$.lineage.parentThreadId') IS NULL
        AND json_extract(t.payload_json,'$.delegatedFrom') IS NULL AND json_extract(t.payload_json,'$.forkedFrom') IS NULL
        AND NOT EXISTS(SELECT 1 FROM orchestration_v2_projection_subagents c WHERE c.child_thread_id=t.thread_id)`);
    const peers: Directory["peers"] = [], journals = new Set<string>();
    let me: string | undefined;
    function add(id: string, pid: string, name: string, provider: string) {
      if (typeof id !== "string" || !/^(?:(?:mcp:)?[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|mcp:launch:[a-f0-9]{64})$/.test(id) ||
          profile?.excludedProjects?.includes(pid) || profile?.scratchProject === pid || profile?.projectAdvisors?.scratchProject === pid) return;
      const root = join(homedir(), "projects", name);
      const rows = primary.all(id, pid, provider, root, model);
      if (rows.length !== 1) return;
      const { file: journal, worktree, choice } = rows[0];
      const effort = provider === "piWorkflows" && pid !== workflows ? sharedEffort(db, id, choice, true) : rows[0].effort;
      if (typeof journal !== "string" || !journal.endsWith(".jsonl")) return;
      if (pid === workflows) {
        if (worktree !== null && (typeof worktree !== "string" || dirname(worktree) !== join(home, "worktrees/qq-workflows"))) return;
      } else if (dirname(journal) !== join(homedir(), ".local/share/qq-workflows/pi/projects", hash(pid), "sessions", hash(id)) ||
          (worktree !== null && (profile.piProjects?.[id]?.directMain || profile.piProjects?.[id]?.mainOrigin)) ||
          !projectCheckout(name, pid, effort, id, worktree, undefined, provider === "piWorkflows")) return;
      requireOk(!journals.has(journal));
      journals.add(journal);
      const address = "pi1:" + hash(JSON.stringify([local, pid, id]));
      if (id === actor) {
        requireOk(!me && pid === project && provider === instance && (worktree ?? root) === process.cwd() &&
          (!projectName || effort === process.env.QQ_PI_EFFORT) && (!seatOnly || (effort ?? "xhigh") === ctx.thinkingLevel) && journal === file);
        me = address;
      } else peers.push({ name, address });
    }
    if (inbox?.environmentId === local) add(inbox.threadId, workflows, "qq-workflows", "piWorkflows");
    if (seatOnly) { requireOk(me); return { me, peers }; }
    for (const [id, entry] of Object.entries(profile?.piProjects ?? {})) {
      const { name, projectId } = entry as { name: string; projectId: string };
      const sources = seats?.[id];
      if (typeof projectId === "string" && projectId && projectId !== workflows && typeof name === "string" &&
          name !== "qq-workflows" && /^[a-z][a-z0-9-]{0,47}$/.test(name) && Array.isArray(sources) &&
          sources.some(s => s.draftCheck !== "advisorOnly")) add(id, projectId, name, "piProject-" + name);
    }
    // Use only existing seats actually running the shared provider. Their
    // project and checkout come from T3, never a caller-supplied name.
    const shared = db.prepare(`SELECT t.project_id AS pid, p.workspace_root AS root
      FROM orchestration_v2_projection_threads t JOIN projection_projects p ON t.project_id=p.project_id
      WHERE t.thread_id=? AND t.provider_instance_id='piWorkflows' AND t.project_id<>? LIMIT 2`);
    for (const id of Object.keys(seats ?? {})) {
      if (Object.hasOwn(profile?.piProjects ?? {},id) || id === inbox?.threadId) continue;
      const rows = shared.all(id,workflows);
      if (rows.length === 1 && typeof rows[0].pid === "string" && typeof rows[0].root === "string")
        add(id,rows[0].pid,basename(rows[0].root),"piWorkflows");
    }
    requireOk(me);
    return { me, peers };
  } finally { db.close(); }
}

export default async function primary(pi: ExtensionAPI) {
  const file = process.env.T3_PI_MCP_EXTENSION_PATH;
  const home = process.env.T3CODE_HOME || join(homedir(), ".t3");
  if (!trustedWorkspace(process.cwd()) || file !== join(home, "caches/pi-t3-mcp-extension.ts") ||
      realpathSync(file) !== file) throw new Error("Expected the verified T3 bridge.");
  const stat = statSync(file);
  if (!stat.isFile() || stat.uid !== process.getuid?.() || (stat.mode & 0o002)) {
    throw new Error("Untrusted T3 bridge permissions.");
  }
  const bridge = (await import(file)).default;
  const request = process.env.QQ_PI_REQUEST;
  const guidance = process.env.QQ_PI_SEAT;
  const profile = process.env.QQ_PI_CONTROLS;
  delete process.env.QQ_PI_SEAT;
  delete process.env.QQ_PI_CONTROLS;
  if (projectName && guidance === undefined) throw Error("Missing project guidance.");
  // T3 sends set_model even for the same model. Pi can then apply a local
  // settings default instead of --thinking. Restore only the verified lead's
  // pinned selection, without persisting a setting or changing worker grants.
  if (sharedSeat && !request) {
    const effort = process.env.QQ_PI_EFFORT;
    requireOk(effort === "high" || effort === "xhigh");
    pi.on("input", (e, ctx) => {
      if (e.source === "rpc" && !e.streamingBehavior && ctx.thinkingLevel !== effort &&
          `${ctx.model?.provider}/${ctx.model?.id}` === model && trustedWorkspace(ctx.cwd, ctx.sessionManager.getSessionFile() ?? ""))
        pi.setThinkingLevel(effort);
    });
  }
  const seat = !projectName && process.env.QQ_PI_PROJECT_ID === workflows ? prefixSeat : undefined;
  let publication: ReturnType<typeof background>;
  let claim: ReturnType<typeof worker> | undefined;
  instructionDelivery(pi, request ? ctx => claim?.(ctx) : undefined,
    projectName && (request || profile) ? guidance : undefined);
  if (request) claim = worker(pi, request, guidance, seat);
  else {
    const history = seat && home === join(homedir(), ".t3");
    const tools = !projectName ? [...names, ...(history ? [historyTool] : [])] :
      ["skill", threadRead, ...(topicRepository ? topicTools : [])];
    publication = background(pi, [...tools, mailTool], seat, cleanTopic, projectTopic);
    if (history) workHistory(pi, seat);
    // background captured the shared system. Add the lead's own rules now
    // so the fork keeps the complete dialogue and never signs those rules.
    if (projectName) projectContext(pi, profile ? profile + "\n\n" + guidance : guidance!);
    else if (guidance) pi.on("before_agent_start", ({systemPromptOptions}) => {
      systemPromptOptions.sections.pi_lead = guidance;
    });
    mailbox(pi, bindMail);
    controls(pi);
  }
  // No configurable MCP servers here. Use T3's public names only. When the
  // server-registration API is present T3 also remaps aliases at message_end.
  const {registerMcpServer: _unused, ...api} = pi;
  let checkedMerge: ToolDefinition<any,any>["execute"] | undefined;
  await bridge({
    ...api,
    registerTool(source) {
      if (request) return;
      const tool = { ...source, label: (source.label ?? source.name).toLowerCase() };
      if (internal.includes(tool.name)) pi.registerTool({...tool, exposure:"deferred"});
      if (projectName && tool.name === threadRead) projectHistory(pi, tool.execute);
      if (!projectName && tool.name === threadRead) return workflowsHistory(pi, tool);
      // Bind the versioned T3 operation privately, regardless of discovery
      // order. The lead sees only the normal signed merge control; no direct
      // route or fallback to the older SHA-only host action is registered.
      if (topicRepository && tool.name === "mcp__t3-code__pull_request_merge_checked_v1") {
        const {required, properties} = (tool.parameters ?? {}) as {
          required?: unknown; properties?: Record<string,{type?:unknown}>;
        };
        const fields = ["repository","number","expectedHeadSha","expectedBaseBranch","expectedHeadBranch"];
        checkedMerge = typeof tool.execute === "function" && Array.isArray(required) && required.length === fields.length &&
          fields.every(k => required.includes(k) && properties?.[k]?.type === (k === "number" ? "integer" : "string"))
          ? tool.execute : undefined;
      }
      if (topicRepository && publication && topicTools.includes(tool.name)) {
        pi.registerTool(publication({...tool,exposure:"model-only"}, () => checkedMerge));
      }
      if (!projectName && names.includes(tool.name)) {
        const direct = {...tool, exposure: "model-only" as const};
        pi.registerTool(publication ? publication(direct) : direct);
      }
    },
  } satisfies Omit<ExtensionAPI, "registerMcpServer">);
}
