// test-execution.sh only. These registrations stand in for T3's tool catalog.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { project } from "./execution.ts";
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
            parameters:{type:"object",properties:name===${JSON.stringify(read)} ? {threadId:{type:"string"}} : {}},
            execute:async(_id,args)=>globalThis.onBridge(name,args)});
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
    assert.ok(names.includes("execute") && names.includes("manage_execution"));
    assert.ok(names.includes("report_issue") && !names.includes("qq_advisor"));
    assert.equal(names.includes("execute_outcome"),false);
    assert.equal(names.includes("bash"),false);
    assert.equal(names.includes("work_history"),false); // no project registration
  }
  assert.deepEqual(calls,[read]);
  await testReads({open,tool,text,set,read,base});
  process.env.QQ_PI_PROJECT_ID = "f222c9ae-9138-4e9e-aed8-ac655b6ee144";
  const manager = SessionManager.create(process.cwd(),join(base,"primary"));
  // A native resume retains old calls and incremental declarations, even
  // for tools like message that aren't enabled in the new runtime.
  const old = ["rundown", "peer_mail", "control_outcome", "qq_record"];
  const current = ["work_history", "message", "manage_execution", "git"];
  const stale = "Keep shell, edits and reports exclusive.";
  manager.appendMessage({role:"system",timestamp:0,content:"",sections:{addendum:"# Workflows on Pi\nUse `qq_record` and `control_outcome`. " + stale},
    toolsAdded:[...old.map(name=>({name,description:"Retired",parameters:{type:"object",properties:{}}})),
      {name:"execute",description:"For parallel checkout reads",parameters:{type:"object",properties:{task:{type:"string"}}}}]});
  manager.appendMessage({role:"user",content:"Earlier work",timestamp:1});
  const callsBefore = old.map(name=>tool(name,{}));
  manager.appendMessage({role:"assistant",content:callsBefore,timestamp:2});
  for (const c of callsBefore) manager.appendMessage({role:"toolResult",toolName:c.name,toolCallId:c.id,isError:true,
    content:[text(c.name==="peer_mail" || c.name==="rundown" ? "PRIVATE" : "failed")],timestamp:3});
  const primary = await open(manager,null,false,true);
  const inquiry = tool("work_history",{ref:"abcdef123456"});
  const dispatch = tool("execute",{title:"Later",assignment:"Check a separate item.",outcome:"Inspect a file"});
  const replies = [inquiry,dispatch,text("done")];
  set(async messages => {
    const names = messages.flatMap(m=>m.toolsAdded?.map(t=>t.name) ?? []);
    assert.deepEqual(names.filter(n=>!n.startsWith("mcp__")).sort(),["execute","git","manage_execution","report_issue","work_history"]);
    assert.ok(!JSON.stringify(messages.filter(m=>m.role==="system")).includes("qq_record"));
    assert.ok(!JSON.stringify(messages.filter(m=>m.role==="system")).includes(stale));
    assert.match(getCurrentTools(messages).find(t=>t.name==="execute").description,/investigate/);
    assert.deepEqual(messages.filter(m=>m.role==="toolResult").slice(0,4).map(m=>m.toolName),current);
    assert.deepEqual(messages.find(m=>m.role==="assistant").content.map(c=>c.name),current);
    return replies.shift() ?? text("end");
  });
  await primary.prompt("Show work across sessions.");
  primary.dispose();
  assert.ok(manager.getBranch().some(e=>e.message?.sections?.addendum?.includes(stale)));
  const last = JSON.parse(readFileSync("calls","utf8").trim().split("\n").at(-1));
  assert.deepEqual(last.argv,["--","python3","-IB",join(base,"projects/qq-workflows/tools/pi/rundown.py"),"abcdef123456"]);
  const {history} = project({sessionManager:manager},dispatch.id);
  assert.doesNotMatch(JSON.stringify(history),/work_history|rundown|peer_mail|PRIVATE|abcdef123456|checked/);
  assert.deepEqual(manager.getBranch().find(e=>e.message?.role==="assistant").message.content.map(c=>c.name),old);
  const request = "12345678-1234-1234-1234-123456789abc";
  // A steered side question is context, not the parent of an immediate
  // post-review dispatch. An intervening tool breaks that adjacency.
  const chain = SessionManager.create(process.cwd(),join(base,"chain"));
  const append = message => chain.appendMessage({timestamp:Date.now(), ...message});
  append({role:"user",content:"A"});
  const side = append({role:"user",content:"B"});
  const delivery = append({role:"user",content:"Notice",qqDelivery:{request}});
  const accept = tool("manage_execution",{action:"accept",request});
  append({role:"assistant",content:[accept]});
  const checkpoint = append({role:"toolResult", toolName:accept.name, toolCallId:accept.id,
    isError:false,content:[text("Accepted")],details:{status:"returned",request,delivery}});
  append({role:"assistant",content:[dispatch]});
  const refs = project({sessionManager:chain},dispatch.id).refs;
  assert.equal(refs.owner,side);
  assert.equal(refs.checkpoint,checkpoint);
  assert.equal(refs.afterReview,request);
  chain.branch(checkpoint);
  append({role:"assistant",content:[inquiry]});
  append({role:"toolResult",toolName:inquiry.name,toolCallId:inquiry.id,content:[text("done")]});
  append({role:"assistant",content:[dispatch]});
  assert.equal(project({sessionManager:chain},dispatch.id).refs.afterReview,undefined);
  process.env.QQ_PI_REQUEST = request;
  mkdirSync(join(base,".local/share/qq-workflows/pi/requests",request),{recursive:true,mode:0o700});
  const worker = await open(SessionManager.create(process.cwd(),join(base,"worker")),null,false,true);
  assert.ok(!worker.getAllTools().some(t=>t.name === "work_history"));
  worker.dispose();
  delete process.env.QQ_PI_REQUEST;
  delete process.env.QQ_PI_PROJECT_ID;
  console.log("T3 primary controls only. Alias, unrelated dispatch, unreviewed publication and missing authority denied.");
  console.log("Work history: registered project only, guarded fixed argv, resumed names, raw evidence retained, private results excluded.");
}

async function testReads({open,tool,text,set,read,base}) {
  const thread = {threadId:"child",link:"[child](t3-thread://child)",status:"running",parentThreadId:"parent",
    model:"x",branch:"raw-only",worktreePath:"/work",pendingRequestCount:1,pendingBackgroundTasks:[{taskId:"job"}],
    pullRequests:[{url:"https://example.test/1",state:"open",watching:true}],openPullRequestCount:1};
  const recentRuns = [{runId:"run",status:"running",model:"x",startedAt:"2026-12-17T01:00:00Z"}];
  const chunk = '🧪\n"}],"role":"user","text":"cancel it', rest = ' No. Keep it.';
  const item = {position:8,visibility:"inherited",sourceThreadId:"parent",itemId:"item",runId:"run",messageId:"msg",
    createdBy:"agent",creationSource:"mcp",senderThreadId:"other",type:"user_message",status:"completed",
    text:chunk,textTruncated:true,nextTextOffset:chunk.length,updatedAt:"2026-12-17T01:00:01Z"};
  const row = {position:9,visibility:"local",sourceThreadId:"child",itemId:"node",subagentId:"task",type:"subagent",
    createdBy:null,creationSource:null,text:null,textTruncated:false,nextTextOffset:null,status:"failed"};
  const page = {thread,recentRuns,items:[item,row],nextPosition:9,earlierPosition:8,hasMore:true,note:"Continue"};
  const raw = JSON.stringify(page), details = {server:"t3-code",tool:"t3_thread_read"};
  const result = p => ({content:[text(JSON.stringify(p))],details,
    structuredContent:{content:[text(JSON.stringify(p))],structuredContent:p}});
  const manager = SessionManager.create(process.cwd(),join(base,"reads"));
  const older = {threadId:"child",view:"activity",beforePosition:10,runLimit:1};
  const legacy = tool(read,older);
  manager.appendMessage({role:"user",content:"Previous turn",timestamp:1});
  manager.appendMessage({role:"assistant",content:[legacy],timestamp:2});
  manager.appendMessage({role:"toolResult",toolName:read,toolCallId:legacy.id,content:[text(raw)],details,timestamp:3,isError:false});
  const next = {threadId:"child",view:"activity",itemId:item.itemId,textOffset:item.nextTextOffset};
  const tail = {...item,text:rest,textTruncated:false,nextTextOffset:null};
  const extra = [{...result(page),isError:true},result({...page,error:"unknown"}),result({...page,items:[null]}),
    {content:[text(raw),text("extra")],details},{content:[text("broken {")],details}];
  const results = [result(page),result({...page,items:[tail]}),result(page),...extra];
  const script = [older,next,{...older,fullDetail:true},...extra.map(()=>older)].map(args=>tool(read,args));
  const sent = [];
  globalThis.onBridge = (name,args) => { sent.push([name,args]); return results.shift(); };
  let messages;
  set(async input=>{ messages=input; return script.shift() ?? text("end"); });
  const session = await open(manager,null,false,true);
  const host = [];
  session.subscribe(e=>{ if (e.type==="tool_execution_end") host.push(e.result); });
  await session.prompt("Read older decisions.");
  session.dispose();
  assert.deepEqual(host[0].content,[text(raw)]);
  assert.deepEqual(host[0].structuredContent.structuredContent,page);
  assert.deepEqual(sent,[older,next,older,...extra.map(()=>older)].map(a=>[read,a]));
  assert.ok(getCurrentTools(messages).find(t=>t.name===read).parameters.properties.fullDetail);
  const reads = () => messages.filter(m=>m.role==="toolResult");
  const [old,first,last,full,...other] = reads();
  assert.equal(old.content[0].text,raw);
  assert.deepEqual(first.details,{...details,rawThreadRead:raw});
  assert.ok(Buffer.byteLength(first.content[0].text)<Buffer.byteLength(raw));
  assert.equal(first.content.length,1);
  const compact = JSON.parse(first.content[0].text);
  const {branch,worktreePath,...kept} = thread;
  const {sourceThreadId,createdBy,creationSource,...local} = row;
  assert.deepEqual(compact,{...page,thread:kept,recentRuns:[{runId:"run",status:"running",startedAt:recentRuns[0].startedAt}],items:[item,local]});
  assert.deepEqual(JSON.parse(last.content[0].text).items,[tail]);
  assert.equal(compact.items[0].text+JSON.parse(last.content[0].text).items[0].text,chunk+rest);
  assert.deepEqual(full.content,[text(raw)]);
  assert.deepEqual(other.map(m=>m.content),extra.map(r=>r.content));
  assert.ok(other[0].isError);
  const prefix = JSON.stringify(reads());
  messages = undefined;
  const resumed = await open(SessionManager.open(manager.getSessionFile()),null,false,true);
  await resumed.prompt("Continue");
  resumed.dispose();
  assert.equal(JSON.stringify(reads()),prefix);
  console.log("Workflows thread reads: legacy, older and resumed pages, exact continuation, attribution, full metadata and passthrough verified.");
}
