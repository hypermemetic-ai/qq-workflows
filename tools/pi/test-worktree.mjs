// test-worktree.py supplies only synthetic projection rows. No model runtime.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { SessionManager, createReadTool } from "@earendil-works/pi-coding-agent";
import { trustedWorkspace, threadRead, profileDir, projectCheckout } from "./execution.ts";
import primary, { bindMail } from "./t3-controls.ts";
import { hash, Handoff, instance, model, projection, route, snapshotDigest, taskKey } from "./handoff.ts";

for (const key of ["net","child","addons"]) assert.equal(process.permission.has(key),false);
const cwd = process.cwd(), env = process.env, actor = env.T3CODE_THREAD_ID, pid = env.QQ_PI_PROJECT_ID;
const phase = process.argv[2], json = JSON.stringify, tables = "orchestration_v2_projection_";
const db = new DatabaseSync(env.HOME+"/.t3/userdata/statev2.sqlite");
const file=env.HOME+"/.t3/userdata/settings.json", original=readFileSync(file,"utf8");
async function withdrawn(test) {
  for (const kind of ["removed","moved","shared"]) {
    const cfg=JSON.parse(original), switches=cfg.projectSettingsOverrides;
    if (kind!=="removed") switches.other=switches[pid];
    if (kind!=="shared") delete switches[pid];
    writeFileSync(file,json(cfg));
    assert.equal(trustedWorkspace(cwd),false,kind);
    await test();
    writeFileSync(file,original);
    assert.equal(trustedWorkspace(cwd),true);
  }
}
const session = phase==="open" ? SessionManager.create(cwd,profileDir+"/sessions/"+hash(actor)) : SessionManager.open(env.QQ_PI_SESSION_FILE);
if (phase==="open") {
  session.appendMessage({role:"user",content:"Handoff excerpt: Correction: use right.",timestamp:1});
  session.appendMessage({role:"assistant",content:[{type:"text",text:"Recover omitted decision."}],timestamp:2});
} else {
  const first = session.getBranch().find(e=>e.message?.role==="user");
  assert.match(first.message.content,/Correction: use right/);
  assert.ok(!json(session.getBranch()).includes("Initial choice"));
  if (phase==="resume") session.appendMessage({role:"user",content:"Resumed",timestamp:3});
}
const ctx = {sessionManager:session, mode:"rpc",cwd, thinkingLevel:"xhigh",signal:new AbortController().signal,
  model:{provider:"openai-codex",id:"gpt-6.3-astra",api:"openai-codex-responses"}, hasPendingMessages:()=>false};
if (phase === "stale") {
  assert.equal(trustedWorkspace(cwd),false);
  assert.throws(()=>bindMail(ctx));
  db.close(); process.exit(0);
}
const thread = {threadId:actor,projectId:pid,providerInstanceId:instance};
const items = db.prepare(`SELECT message_id AS itemId,json_extract(payload_json,'$.text') AS body FROM ${tables}messages
  WHERE thread_id=? AND run_id='original' ORDER BY message_id`).all(actor);
globalThis.historyTool = {name:threadRead,async execute(_,args) {
  assert.equal(args.threadId,actor);
  const start = args.textOffset ?? 0, end = start+args.maxCharsPerItem;
  const page = items.map(({itemId,body})=>({itemId,text:body.slice(start,end),nextTextOffset:end<body.length?end:null,
    sourceThreadId:actor,visibility:"local",type:"user_message",createdBy:"user"}));
  return {content:[{type:"text",text:json({thread,items:page,hasMore:false})}]};
}};
const tools = {}, hooks = {};
let active;
const api = {registerTool:t=>tools[t.name]=t,on:(k,h)=>hooks[k]=h,setActiveTools:names=>active=names};
await primary(api);
if (phase==="open") {
  assert.throws(()=>bindMail(ctx));
  assert.ok(!tools.message);
  db.prepare(`UPDATE ${tables}provider_threads SET payload_json=? WHERE provider_thread_id='new'`)
    .run(json({nativeThreadRef:{driver:"pi",strength:"strong",nativeId:session.getSessionFile()}}));
}
hooks.before_agent_start({},ctx);
assert.deepEqual(tools.git.parameters.properties.action.enum,["status","cached"]);
assert.ok(tools.review && tools.skill && tools.message && !tools.report_issue && !tools.work_history);
assert.equal(bindMail(ctx).me,"pi1:"+hash(json(["fixture",pid,actor])));
await withdrawn(async()=>{
  assert.throws(()=>bindMail(ctx));
  const invoke=(name,args)=>tools[name].execute("no-access",args,ctx.signal,null,ctx);
  await assert.rejects(invoke("execute",{task:"Read marker"}),/Missing or superseded execution authority/);
  await assert.rejects(invoke("review",{draft:"Private"}),/Expected an authorized Pi session/);
  await assert.rejects(invoke("message",{action:"peers"}),/No current private mail binding/);
});
assert.equal(projectCheckout("logic",pid,"xhigh",actor,cwd),cwd);
assert.equal(projectCheckout("logic",pid,"xhigh","sibling",cwd),undefined);
assert.ok(!trustedWorkspace(env.HOME+"/projects/logic"));
const get = async args=>JSON.parse((await tools[threadRead].execute("read",args,ctx.signal,null,ctx)).content[0].text).items;
await assert.rejects(get({threadId:"foreign"}),/Only this conversation/);
const [old,correction] = await get({afterPosition:-1});
assert.equal(old.createdBy,"user");assert.equal(correction.text,"Correction: use right.");
const [first] = await get({itemId:old.itemId});
const [rest] = await get({itemId:old.itemId,textOffset:first.nextTextOffset});
assert.equal(first.nextTextOffset,4000); assert.equal(first.text+rest.text,items[0].body);
assert.match(first.text,/Initial choice: left/);
if (phase==="resume") {
  // Exercise the real signed worker claim and read boundary without starting inference.
  const store = new Handoff(undefined,true), request = store.id;
  const child = SessionManager.create(cwd,profileDir+"/sessions/"+hash("child"));
  const refs = {parent:session.getSessionId(),parentFile:session.getSessionFile(),inspection:"read-only"};
  const key = snapshotDigest(store.save("snapshot",{...route(ctx),refs,thread:actor,request,history:[],system:"Fixture",outcome:"Read marker"}),refs.inspection);
  const taskId="delegated-task:"+encodeURIComponent(":delegate-task:"+taskKey(request,key));
  const grant={...refs,request,thread:actor,taskId,childThreadId:"child",status:"dispatched",effort:"xhigh",prompt:"Check marker",
    presentation:{title:"Check marker",snapshotHash:key}};
  store.save("grant",grant);
  const selection={instanceId:instance,model,options:[{id:"thinking",value:"xhigh"}]};
  const insert=(name,...args)=>db.prepare(`INSERT INTO ${tables+name} VALUES(${args.map(()=>"?")})`)
    .run(...args.map(a=>a && typeof a==="object" ? json(a) : a));
  insert("threads","child",pid,instance,"full-access",null,null,"worker",{id:"child",projectId:pid,worktreePath:cwd,
    modelSelection:selection,lineage:{relationshipToParent:"subagent",parentThreadId:actor},forkedFrom:{nodeId:taskId}});
  insert("provider_threads","child","worker","pi",null,instance,{nativeThreadRef:{nativeId:child.getSessionFile()}});
  insert("runs","child","job","worker",instance,"running",1,{userMessageId:"opening"});
  insert("messages","child","job","user","opening",{createdBy:"agent",creationSource:"mcp",senderThreadId:actor,text:grant.prompt});
  insert("subagents",actor,"child","run",taskId,instance,"app_owned","pi",{...thread,id:taskId,title:grant.prompt,prompt:grant.prompt,
    model,modelSelection:selection,driver:"pi",origin:"app_owned",createdBy:"agent",parentNodeId:"root",runId:"run",
    status:"running",childThreadId:"child",completionWake:"always"});
  insert("messages",actor,"run","user","notice",{creationSource:"server",text:"notice",
    delegatedCompletion:{parentRunId:"run",taskIds:[taskId]}});
  assert.equal(projection(grant,"notice").runId,"run");
  await withdrawn(()=>assert.throws(()=>projection(grant,"notice")));
  Object.assign(env,{T3CODE_THREAD_ID:"child",QQ_PI_REQUEST:request,QQ_PI_SEAT:"Shared"});delete env.QQ_PI_REVIEW;
  const worker = {...ctx,sessionManager:child};
  assert.throws(()=>bindMail(worker));
  await primary(api);
  assert.equal(hooks.input({source:"rpc",text:"Task\n\n"+grant.prompt},worker).text,"Read marker");
  assert.ok(active.includes("read") && !active.includes("write") && !active.includes("message"));
  const call={toolName:"read",input:{path:"dirty"}};
  assert.equal(hooks.tool_call(call,worker),undefined);
  assert.equal(call.input.path,cwd+"/dirty");
  assert.equal((await createReadTool(cwd).execute("marker",call.input)).content[0].text,"Existing edits");
  await withdrawn(()=>assert.equal(hooks.tool_call(call,worker).block,true));
  const move = db.prepare(`UPDATE ${tables}threads SET payload_json=json_set(payload_json,'$.worktreePath',?) WHERE thread_id=?`);
  const sibling = cwd.replace("chosen branch","sibling");
  move.run(sibling,actor);
  assert.throws(()=>projection(grant));
  move.run(sibling,"child");
  assert.throws(()=>projection(grant));
  assert.equal(hooks.tool_call(call,worker).block,true);
  move.run(cwd,actor); move.run(cwd,"child");
  console.log("Scoped history + correction reopened, signed child read in pinned worktree. Lost exclusive override blocked dispatch, review, mail and running child calls.");
}
db.close();
