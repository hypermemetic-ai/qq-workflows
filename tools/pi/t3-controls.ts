// A failed import must never leave an unrestricted bridge loaded. T3 still
// owns transport, validation and the permission hooks.
import { readFileSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI, Skill, ToolDefinition } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import controls, { workHistory } from "./controls.ts";
import background, { internal } from "./background.ts";
import worker from "./worker.ts";
import { mailTool, projectName, reviewTool, threadRead, trustedWorkspace } from "./execution.ts";
import { instance, thread } from "./handoff.ts";

const names = [
  "t3_thread_read", "request_secret",
  "pull_request_create", "pull_request_read", "pull_request_merge",
  "link_pull_request", "link_pull_requests", "watch_pull_request", "unwatch_pull_request",
  "ci_logs", "ci_rerun",
].map(name => "mcp__t3-code__" + name);

// T3 handoffs list only some omitted IDs. Let a lead page its own local
// dialogue or reopen one item, never select a peer, child or linked host.
function projectHistory(pi: ExtensionAPI, read: ToolDefinition["execute"]) {
  pi.registerTool({
    name: threadRead, label: "Thread history", exposure: "model-only",
    description: "This thread only. Find omitted items from afterPosition=-1, then nextPosition. Read by itemId; continue with textOffset=nextTextOffset.",
    parameters: Type.Object({
      threadId: Type.Optional(Type.String()), view: Type.Optional(Type.Literal("activity")),
      afterPosition: Type.Optional(Type.Integer({minimum:-1})), itemId: Type.Optional(Type.String({minLength:1})),
      textOffset: Type.Optional(Type.Integer({minimum:0})), maxCharsPerItem: Type.Optional(Type.Integer({minimum:1, maximum:4000})),
    }, {additionalProperties:false}),
    async execute(call, args, signal, _update, ctx) {
      const threadId = thread();
      if (!trustedWorkspace(ctx.cwd) || (args.threadId !== undefined && args.threadId !== threadId))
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
  pi.on("before_agent_start", (e) => {
    skills = e.systemPromptOptions.skills.filter(s => !s.disableModelInvocation);
    const catalog = skills.map(s => `${s.name}: ${s.description}`).join("\n");
    return { systemPrompt: `${e.systemPrompt}\n\n${guidance}\n\nUse skill by name when relevant:\n${catalog}` };
  });
  // With no general read tool Pi doesn't advertise skills. Use only its
  // explicitly loaded catalog, never a path selected by the model.
  pi.registerTool({
    name: "skill", label: "Skill", exposure: "model-only", description: "Read a listed skill by name.",
    parameters: Type.Object({name: Type.String()}, {additionalProperties: false}),
    async execute(_id, {name}) {
      const skill = skills.find(s => s.name === name);
      if (!skill) throw Error("Unknown skill.");
      return {content: [{type: "text", text: readFileSync(skill.filePath, "utf8")}], details: {}};
    }
  });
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
  const guidance = projectName ? process.env.QQ_PI_SEAT : undefined;
  delete process.env.QQ_PI_SEAT;
  if (projectName && guidance === undefined) throw Error("Missing project guidance.");
  if (request) worker(pi, request, guidance);
  else {
    if (guidance !== undefined) {
      background(pi, ["skill", threadRead, ...(process.env.QQ_PI_REVIEW ? [reviewTool] : [])]);
      projectContext(pi, guidance);
    } else {
      const mail = process.env.QQ_PI_MAIL === "1" && home === join(homedir(), ".t3")
        ? (await import("./mail.ts")).enrolled() : undefined;
      background(pi,[...names, ...workHistory(pi), ...(mail ? [mailTool] : [])]);
      mail?.(pi);
    }
    controls(pi);
  }
  // No configurable MCP servers here. Use T3's public names only. When the
  // server-registration API is present T3 also remaps aliases at message_end.
  const {registerMcpServer: _unused, ...api} = pi;
  await bridge({
    ...api,
    registerTool(tool) {
      if (request) return;
      if (internal.includes(tool.name)) pi.registerTool({...tool, exposure:"deferred"});
      if (projectName && tool.name === threadRead) projectHistory(pi, tool.execute);
      if (!projectName && names.includes(tool.name)) pi.registerTool({...tool, exposure: "model-only"});
    },
  } satisfies Omit<ExtensionAPI, "registerMcpServer">);
}
