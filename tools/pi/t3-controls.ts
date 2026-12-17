// A failed import must never leave an unrestricted bridge loaded. T3 still
// owns transport, validation and the permission hooks.
import { realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import controls, { workHistory } from "./controls.ts";
import background, { internal } from "./background.ts";
import worker from "./worker.ts";
import { mailTool, trustedWorkspace } from "./execution.ts";

const names = [
  "t3_thread_read", "request_secret",
  "pull_request_create", "pull_request_read", "pull_request_merge",
  "link_pull_request", "link_pull_requests", "watch_pull_request", "unwatch_pull_request",
  "ci_logs", "ci_rerun",
].map(name => "mcp__t3-code__" + name);

export default async function primary(pi: ExtensionAPI) {
  const file = process.env.T3_PI_MCP_EXTENSION_PATH;
  const home = process.env.T3CODE_HOME || join(homedir(), ".t3");
  if (!trustedWorkspace(process.cwd()) || file !== join(home, "caches/pi-t3-mcp-extension.ts") ||
      realpathSync(file) !== file) throw new Error("Expected the verified Workflows T3 bridge.");
  const stat = statSync(file);
  if (!stat.isFile() || stat.uid !== process.getuid?.() || (stat.mode & 0o002)) {
    throw new Error("Untrusted T3 bridge permissions.");
  }
  const bridge = (await import(file)).default;
  const request = process.env.QQ_PI_REQUEST;
  if (request) worker(pi,request);
  else {
    const mail = process.env.QQ_PI_MAIL === "1" && home === join(homedir(), ".t3")
      ? (await import("./mail.ts")).enrolled() : undefined;
    background(pi,[...names, ...workHistory(pi), ...(mail ? [mailTool] : [])]);
    mail?.(pi);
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
      if (names.includes(tool.name)) pi.registerTool({...tool, exposure: "model-only"});
    },
  } satisfies Omit<ExtensionAPI, "registerMcpServer">);
}
