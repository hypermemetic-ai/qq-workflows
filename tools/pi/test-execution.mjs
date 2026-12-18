import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager } from "@earendil-works/pi-coding-agent";
import { createAssistantMessageEventStream, getCurrentSystemPrompt, getCurrentTools } from "@earendil-works/pi-ai";
import execution from "./execution.ts";
import {choose, prefixes, readerWave} from "./checkpoint.ts";
import {Handoff} from "./handoff.ts";

if (process.env.HOME !== process.cwd() || !process.env.TMPDIR) throw new Error("Run test-execution.sh");
if (process.permission) for (const p of ["net","child","addons"]) assert.equal(process.permission.has(p),false);
globalThis.fetch = () => { throw new Error("Unexpected network request"); };
const worktree = process.cwd() + "/projects/qq-workflows";
mkdirSync(worktree, {recursive:true});
process.chdir(worktree);
const path = "example.txt";
const privateText = "worker-only detail: slope 17";
const returned = "Verified the slope from the fixture.";
writeFileSync(path, privateText);
process.env.QQ_PI_INPUTS = JSON.stringify([path]);
const text = value => ({type:"text", text:value});
let serial = 0;
const tool = (name, args) => ({type:"toolCall", id:"request-" + (++serial), name, arguments:args});
// Neither a half exchange nor invisible reasoning earns a checkpoint.
{
  const user = content => ({role:'user',content,timestamp:1});
  const [a,b] = [tool('read',{}),tool('read',{})];
  const result = t => ({role:'toolResult',toolCallId:t.id,content:[text('ok')]});
  const history = [user('same'),{role:'assistant',content:[a,b]},result(b),result(a)];
  const cuts = prefixes(history);
  assert.deepEqual(cuts.map(c=>c.end), [1,4]);
  assert.equal(prefixes([{role:'assistant',content:[{type:'thinking',thinking:'x'.repeat(20000)}]}]).length,0);
  assert.equal(choose([cuts,cuts],cuts[1].tokens+1),undefined);
  assert.equal(choose([cuts,cuts],cuts[1].tokens).end,4);
  assert.equal(choose([cuts,prefixes([user('different')])],0),undefined);
  for (const [lengths,end] of [[[20,140,142,144,146],2],[[140,142,144,146],1],[[30,40,60,120,130],4]]) {
    const readers = lengths.map((_,i) => lengths.slice(0,i+1).map((tokens,j)=>({key:String(j),end:j+1,tokens})));
    assert.equal(choose(readers,1).end,end);
    assert.equal(choose(readers.reverse(),1).end,end);
  }
  // Real Pi branches, including a fork that still retains an earlier sibling.
  const manager = SessionManager.inMemory(), jobs = new Map(), join = readerWave();
  function add(system = 'base') {
    const store = new Handoff(undefined,true), call = manager.appendMessage(user('fork'));
    join(store,jobs,{sessionManager:manager},system,call);
    jobs.set(store.id,{callEntry:call});
    return store.read('wave');
  }
  const root = add(), first = jobs.get(root).callEntry;
  assert.equal(add(),root);
  manager.branch(first);
  const fork = add();
  assert.notEqual(fork,root);
  manager.appendContextEdit(first,{content:'changed'});
  const edit = add();
  assert.notEqual(edit,fork);
  manager.appendCompaction('cut',first,999);
  const cut = add();
  assert.notEqual(cut,edit);
  assert.notEqual(add('other'),cut);
  const store = new Handoff(root);
  assert.ok(store.publish('example',1));
  assert.ok(!store.publish('example',2));
  assert.equal(store.read('example'),1);
  writeFileSync(store.dir+'/example',readFileSync(store.dir+'/example','utf8')+'0');
  assert.throws(()=>store.read('example'));
  console.log('Checkpoint floor, ties, complete pairs, branches, edits, compaction and signed single publication verified.');
}
const runtime = await ModelRuntime.create({modelsPath:null,refreshOnCreate:false});
let answer;
const routes = [];
const provider = "openai-codex", modelId = "gpt-6.3-astra";
runtime.registerProvider(provider, {
  api:"openai-codex-responses", apiKey:"offline-test", baseUrl:"http://localhost.invalid",
  models:[{id:modelId, name:"fixture", reasoning:true, input:["text"],
    thinkingLevelMap:runtime.getModel(provider,modelId).thinkingLevelMap,
    cost:{input:0,output:0,cacheRead:0,cacheWrite:0}, contextWindow:128000,maxTokens:5000}],
  streamSimple(model, context, options) {
    const stream = createAssistantMessageEventStream();
    queueMicrotask(async () => {
      const reply = {role:"assistant", api:model.api, provider:model.provider, model:model.id,
        usage:{input:1,output:1,cacheRead:0,cacheWrite:0,totalTokens:2,cost:{input:0,output:0,cacheRead:0,cacheWrite:0,total:0}},
        stopReason:"stop",timestamp:Date.now(),content:[]};
      try {
        const input = {model:model.id, service_tier:"priority"};
        const body = await options.onPayload?.(input,model) ?? input;
        routes.push(body?.service_tier);
        const message = await answer(context.messages, options, reply.usage);
        reply.content.push(...[message].flat());
        if (reply.content.some(c=>c.type === "toolCall")) reply.stopReason = message.truncated ? "length" : "toolUse";
        stream.push({type:"start", partial:reply});
        stream.push({type:"done",reason:reply.stopReason,message:reply});
      } catch (error) {
        reply.stopReason = options.signal.aborted ? "aborted" : "error";
        reply.errorMessage = error.message;
        stream.push({type:"error",reason:reply.stopReason,error:reply});
      }
      stream.end();
    });
    return stream;
  }
});

async function open(manager, policy, includeControls = false, primary = false) {
  const settingsManager = SettingsManager.inMemory({retry:{enabled:false},compaction:{enabled:false}});
  const resourceLoader = new DefaultResourceLoader({
    cwd:process.cwd(), agentDir:process.env.PI_CODING_AGENT_DIR, settingsManager, noExtensions:true, noSkills:true, noPromptTemplates:true, noThemes:true,
    noContextFiles:true,systemPrompt:"Standing context.",extensionFactories:primary
      ? [(await import("./t3-controls.ts")).default]
      : [execution, policy, ...(includeControls ? [(await import("./controls.ts")).default] : [])],
  });
  await resourceLoader.reload();
  const {session, extensionsResult} = await createAgentSession({
    modelRuntime:runtime,model:runtime.getModel(provider,modelId),
    thinkingLevel:process.env.QQ_PI_EFFORT,
    settingsManager,sessionManager:manager,resourceLoader,
    noTools:"builtin",excludeTools:primary ? [] : ["mcp__*"]});
  assert.deepEqual(extensionsResult.errors, []);
  await session.bindExtensions({onError:e=>console.error(e.message)});
  return session;
}

async function check(kind, expected) {
  routes.length = 0;
  process.env.QQ_PI_EFFORT = kind === "ok" ? "xhigh" : "high";
  const workspace = ["write", "fix", "unverified", "blocked", "bash", "outside", "nobridge", "restricted"].includes(kind);
  if (workspace) {
    process.env.QQ_PI_WORKSPACE = "1";
    process.env.T3CODE_THREAD_ID = "test-thread";
    process.env.T3_PI_MCP_EXTENSION_PATH = "simulated";
    process.env.T3_PI_RUNTIME_MODE = kind === "restricted" ? "approval-required" : "full-access";
    if (kind === "nobridge") delete process.env.T3_PI_MCP_EXTENSION_PATH;
  } else delete process.env.QQ_PI_WORKSPACE;
  if (kind === "outside") process.chdir(process.env.HOME);
  const manager = SessionManager.create(process.cwd(), process.cwd() + "/sessions");
  manager.appendMessage({role:"user",content:"old omitted text",timestamp:0});
  manager.appendCompaction("summary of prior design", null, 20);
  const id = manager.appendMessage({role:"user",content:"bad instruction",timestamp:1});
  manager.appendContextEdit(id,{content:"updated plan"});
  const checks = [], seen = [];
  const session = await open(manager, pi => pi.on("tool_call", e => {
    if (e.parentToolCallId) checks.push({name:e.toolName, input:e.input});
    if (kind === "blocked" && e.toolName === "read" || kind === "bash" && e.toolName === "bash") {
      return {block:true,reason:"permission test"};
    }
  }));
  assert.equal(session.getToolDefinition("execute").label,"execute");
  let workerCount = 0, cancelled, aborted = false;
  const output = "fixture-" + kind + ".txt";
  answer = async (messages, options) => {
    const tools = getCurrentTools(messages).map(t=>t.name).sort();
    const worker = !tools.includes("execute");
    seen.push({tools,worker,effort:options.reasoning,messages:structuredClone(messages)});
    if (seen.length > 8) throw new Error("loop");
    if (!worker) {
      if (seen.length === 1) return kind === "direct" ? tool("write",{path:output,content:"unapproved"})
        : tool("execute",{task:"Check slope.", ...(kind === "write" ? {constraints:"Verify the write."} : {})});
      // Two checked executions on one branch for the mixed-version record test.
      if (kind === "write" && workerCount === 3) return tool("execute",{outcome:"Recheck write."});
      return text("back at design");
    }
    workerCount++;
    if (kind === "write" && workerCount === 4) {
      assert.match(JSON.stringify(messages),/Prior worker evidence.*Verified the slope.*Trace execution/);
      assert.ok(!messages.some(m=>m.role==="toolResult"));
      return tool("read",{path:output});
    }
    if (workerCount === 1) {
      if (kind === "blocked") return tool("read",{path});
      if (kind === "forbidden") return tool("read",{path:"../secret.txt"});
      if (kind === "recursive") return tool("execute",{outcome:"recurse"});
      if (kind === "bash") return tool("bash",{command:"echo 'testing'"});
      if (kind === "fix") return tool("read",{path:"missing.txt"});
      if (kind === "write" || kind === "unverified") return tool("write",{path:output,content:privateText});
      return tool("read",{path});
    }
    if (workerCount === 2) {
      if (kind === "fix" || kind === "write") return tool("read",{path:kind === "fix" ? path : output});
      if (kind === "error") throw new Error(privateText);
      if (kind === "steer" || kind === "cancel") {
        options.signal.addEventListener("abort",()=>{aborted=true},{once:true});
        if (kind === "steer") await session.steer("changed while working");
        else cancelled = session.abort();
        if (aborted) throw new Error("aborted");
      }
    }
    return text(returned);
  };
  await session.prompt("current owner correction");
  await cancelled;
  session.dispose();
  const resumed = SessionManager.open(manager.getSessionFile());
  const entries = resumed.getBranch();
  const links = entries.filter(e=>e.type === "custom" && e.customType === "qq.execution").map(e=>e.data);
  const compact = entries.filter(e=>e.type === "message" && e.message.role === "toolResult").at(-1)?.message;
  const status = links.at(-1)?.status ?? "not-started";
  console.log(kind,status, "provider requests",seen.length,"nested",checks.map(c=>c.name).join(","));
  assert.deepEqual(routes,seen.map(()=>undefined));
  if (status !== expected) console.log(JSON.stringify(compact),JSON.stringify(entries.at(-1)));
  assert.equal(status,expected);
  assert.equal(JSON.stringify(entries).includes(privateText),false);
  assert.equal(compact?.nestedCalls,undefined);
  if (kind === "outside") process.chdir(worktree);
  for (const event of seen) {
    const prompt = getCurrentSystemPrompt(event.messages);
    assert.equal(prompt.includes("decisive observation and its source"),event.worker);
    assert.equal(prompt.includes("rerunning that check"),event.worker);
    assert.equal(event.effort,kind === "ok" ? "xhigh" : "high");
    assert.deepEqual(event.tools,event.worker ? workspace ? ["bash","edit","find","grep","ls","read","write"] : ["read"] : ["execute"]);
  }
  if (kind === "direct") assert.equal(existsSync(output),false);
  if (expected === "not-started") {
    assert.equal(workerCount,0);
    assert.ok(compact?.isError);
    return;
  }
  const ref = links.at(-1);
  assert.equal(ref.parent,resumed.getSessionId());
  assert.equal(resumed.getEntry(ref.callEntry).parentId,ref.checkpoint);
  const worker = SessionManager.open(ref.workerFile);
  assert.equal(worker.getSessionId(),ref.worker);
  assert.equal(worker.getHeader().parentSession,resumed.getSessionFile());
  const {digest, ...workerRef} = ref;
  assert.deepEqual(worker.getLeafEntry().data,workerRef);
  const initial = JSON.stringify(seen[1].messages);
  for (const marker of ["summary of prior design","updated plan","current owner correction","[Architect] Assignment: Check slope.","Standing context."]) {
    assert.ok(initial.includes(marker),marker);
  }
  for (const marker of ["bad instruction","old omitted text",ref.call]) assert.ok(!initial.includes(marker),marker);
  if (status === "returned") {
    if (kind === "write" && !process.permission) await (await import("./test-record.mjs")).checkRecord(resumed,ref);
    assert.equal(worker.getEntry(ref.last).message.role,"assistant");
    assert.equal(worker.getEntry(ref.last).message.stopReason,"stop");
    assert.ok(JSON.stringify(seen.at(-2).messages).includes(privateText));
    assert.ok(!JSON.stringify(seen.at(-1).messages).includes(privateText));
    assert.ok(JSON.stringify(compact.content).includes(returned));
    if (kind === "write") assert.equal(readFileSync(output,"utf8"),privateText);
    if (kind === "fix") {
      assert.equal(ref.errors,1);
      assert.ok(JSON.stringify(compact.content).includes("Earlier tool failures"));
    }
    if (kind === "ok") {
      // Rebuild the parent through the public SDK. It sees the prior short
      // result and the exact branch. Its worker never inherits the old trace.
      const restart = await open(resumed,()=>{});
      const before = seen.length;
      await restart.prompt("rejoin");
      restart.dispose();
      assert.equal(seen.length,before+1);
      assert.equal(routes.at(-1),undefined);
      assert.equal(seen.at(-1).effort,"xhigh");
      assert.ok(JSON.stringify(seen.at(-1).messages).includes(returned));
      assert.ok(!JSON.stringify(seen.at(-1).messages).includes(privateText));
      assert.equal(restart.sessionId,ref.parent);
    }
  } else assert.ok(!JSON.stringify(entries).includes(returned));
  if (kind === "cancel" || kind === "steer") assert.ok(aborted);
  if (kind === "steer") assert.ok(JSON.stringify(entries).includes("changed while working"));
  if (kind === "bash") {
    assert.equal(checks[0].name,"bash");
    assert.equal(checks[0].input.command,"echo 'testing'");
  }
}
for (const [kind,status] of Object.entries({
  ok:"returned",direct:"not-started",forbidden:"failed",recursive:"failed",error:"failed",
  steer:"superseded",cancel:"cancelled",outside:"not-started",nobridge:"not-started",
  restricted:"not-started",blocked:"failed",bash:"failed",write:"returned",
  unverified:"failed",fix:"returned"
})) await check(kind,status);
const helpers = {open,tool,text,set:f=>{answer=f;}};
if (!process.permission) await (await import("./test-controls.mjs")).testControls(helpers);
await (await import("./test-t3-controls.mjs")).testBridge(helpers);
if (process.permission) await (await import("./test-handoff.mjs")).testHandoff(helpers);
