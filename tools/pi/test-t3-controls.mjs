// test-execution.sh only. These registrations stand in for T3's tool catalog.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { getCurrentTools } from "@earendil-works/pi-ai";

export async function testBridge({open,tool,text,set}) {
  const base = process.env.HOME;
  assert.equal(base, process.env.TMPDIR);
  const cache = join(base,".t3/caches");
  mkdirSync(cache,{recursive:true});
  const path = join(cache,"pi-t3-mcp-extension.ts");
  Object.assign(process.env,{T3_PI_MCP_EXTENSION_PATH:path,T3_PI_RUNTIME_MODE:"full-access",
    T3CODE_THREAD_ID:"test-thread",QQ_PI_WORKSPACE:"1"});
  const prefix = "mcp__t3-code__";
  const read = prefix+"t3_thread_read", other = prefix+"delegate_task", alias = "mcp__t3_code__t3_thread_read";
  const expected = ["t3_thread_read","request_secret","pull_request_create","pull_request_read","pull_request_merge",
    "link_pull_request","link_pull_requests","watch_pull_request","unwatch_pull_request","ci_logs","ci_rerun"].map(n=>prefix+n);
  const calls = [];
  // Simulate a slow first catalog, including T3's deferred public tools and aliases.
  globalThis.onBridge = name => {
    calls.push(name);
    return {content:[text("read ok")],details:{}};
  };
  writeFileSync(path,`
    export default function(pi) {
      if (typeof pi.registerMcpServer === "function") throw Error("T3 alias rewriting enabled");
      pi.on("session_start", async () => {
        await Promise.resolve();
        for (const name of ${JSON.stringify([...expected,other,alias])}) {
          pi.registerTool({name,label:name,description:name,exposure:"deferred",
            parameters:{type:"object",properties:{}},execute:async()=>globalThis.onBridge(name)});
        }
      });
    }
  `,{mode:0o600});
  const session = await open(SessionManager.create(process.cwd(),join(base,"bridge")),null,false,true);
  const observed = [];
  const script = [tool(read,{}),tool(alias,{}),tool(other,{}),
    tool("execute_outcome",{outcome:"Retired name must not dispatch"}),
    tool(prefix+"pull_request_create",{}),tool(prefix+"pull_request_merge",{}),tool("execute",{
      title:"Check permissions",assignment:"Verify the approved tool list.",outcome:"Try a forbidden tool"}),
    text("finished")];
  set(async messages => {
    observed.push(getCurrentTools(messages).map(t=>t.name));
    return script.shift() ?? text("end");
  });
  await session.prompt("Test an approved read and denied calls.");
  session.dispose();
  assert.equal(observed.length,8);
  for(const names of observed) {
    assert.deepEqual(names.filter(n=>n.startsWith("mcp__")).sort(),expected.sort());
    assert.ok(names.includes("execute") && names.includes("control_outcome"));
    assert.ok(names.includes("report_issue") && !names.includes("qq_advisor"));
    assert.equal(names.includes("execute_outcome"),false);
    assert.equal(names.includes("bash"),false);
  }
  assert.deepEqual(calls,[read]);
  console.log("T3 primary controls only. Alias, unrelated dispatch, unreviewed publication and missing authority denied.");
}
