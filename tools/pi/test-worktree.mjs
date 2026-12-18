// test-worktree.py supplies only synthetic projection rows. No model runtime.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { SessionManager, createReadTool } from "@earendil-works/pi-coding-agent";
import { trustedWorkspace, threadRead, profileDir, projectCheckout } from "./execution.ts";
import primary, { bindMail } from "./t3-controls.ts";
import { hash, Handoff, instance, model, projection, route } from "./handoff.ts";

for (const key of ["net","child","addons"]) assert.equal(process.permission.has(key),false);
const cwd = process.cwd(), env = process.env, actor = env.T3CODE_THREAD_ID, pid = env.QQ_PI_PROJECT_ID;
const phase = process.argv[2], json = JSON.stringify, tables = "orchestration_v2_projection_";
const db = new DatabaseSync(env.HOME+"/.t3/userdata/statev2.sqlite");
const file=env.HOME+"/.t3/userdata/settings.json", original=readFileSync(file,"utf8");
const shared = !!env.QQ_PI_SHARED_SEAT;
assert.equal(instance,shared ? "piWorkflows" : "piProject-logic");
async function withdrawn(test) {
  if(shared){
    const path = env.HOME+"/.t3/workflow-support/registry.json", text=readFileSync(path,"utf8");
    for(const alter of [r=>delete r.seats[actor],r=>r.seats[actor][0].scope="other",
        r=>r.architectProfile.piProjects={[actor]:{directMain:true}},r=>r.architectProfile.excludedProjects=[pid]]){
      const record=JSON.parse(text);alter(record);writeFileSync(path,json(record));
      assert.equal(trustedWorkspace(cwd),false);await test();writeFileSync(path,text);
    }
    const settings=JSON.parse(original);
    settings.projectSettingsOverrides={[pid]:{providerInstances:{piWorkflows:{enabled:false}}}};
    writeFileSync(file,json(settings));assert.equal(trustedWorkspace(cwd),false);await test();
    writeFileSync(file,original);assert.ok(trustedWorkspace(cwd));return;
  }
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
const tools = {}, hooks = {}, firstHook = {}, before = [];
let active;
const api = {appendEntry:(key,data)=>session.appendCustomEntry(key,data),registerTool:t=>tools[t.name]=t,on:(k,h)=>{
  if(k==="before_agent_start")before.push(h);
  firstHook[k]??=h;hooks[k]=h;
},getActiveTools:()=>active??[],setActiveTools:names=>active=names};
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
assert.ok(!Object.keys(tools).some(name=>/pull_request|request_secret|ci_rerun/.test(name)));
assert.equal(bindMail(ctx).me,"pi1:"+hash(json(["fixture",pid,actor])));
if (shared) {
  const pick={instanceId:instance,model};
  for (const table of ["threads","runs"]) {
    const update=db.prepare(`UPDATE ${tables+table} SET payload_json=json_set(payload_json,'$.modelSelection',json(?))
      WHERE thread_id=? ${table==="runs" ? "AND run_id='run'" : ""}`);
    for (const options of [null,[],[{id:"thinking",value:"high"}]]) {
      update.run(json({...pick,options}),actor);
      assert.equal(trustedWorkspace(cwd),false);
      assert.throws(()=>route(ctx));assert.throws(()=>bindMail(ctx));
    }
    update.run(json({...pick,options:[{id:"thinking",value:"xhigh"}]}),actor);
    assert.equal(route(ctx).effort,"xhigh");
    update.run(json(pick),actor);
  }
}
assert.ok(!trustedWorkspace(env.HOME+"/projects/qq-workflows"));
await withdrawn(async()=>{
  assert.throws(()=>bindMail(ctx));
  const invoke=(name,args)=>tools[name].execute("no-access",args,ctx.signal,null,ctx);
  await assert.rejects(invoke("execute",{task:"Read marker"}),/Missing or superseded execution authority/);
  await assert.rejects(invoke("review",{draft:"Private"}),/Expected an authorized Pi session/);
  await assert.rejects(invoke("message",{action:"peers"}),/No current private mail binding/);
});
assert.equal(projectCheckout("logic",pid,"xhigh",actor,cwd,undefined,shared),cwd);
assert.equal(projectCheckout("logic",pid,"xhigh","sibling",cwd,undefined,shared),undefined);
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
  const child = SessionManager.create(cwd,profileDir+"/sessions/"+hash("child"));
  const selection={instanceId:instance,model,options:[{id:"thinking",value:"xhigh"}]};
  const insert=(name,...args)=>db.prepare(`INSERT INTO ${tables+name} VALUES(${args.map(()=>"?")})`)
    .run(...args.map(a=>a && typeof a==="object" ? json(a) : a));
  const result = v=>({result:{content:[{type:"text",text:json(v)}]}});
  const input = {task:"Check marker",constraints:"read-only"};
  session.appendMessage({role:"assistant",content:[{type:"toolCall",id:"check",name:"execute",arguments:input}],timestamp:4});
  const notice = taskId=>"Delegated task node:"+taskId;
  ctx.executeTool=async (tool,args)=>{
    if (tool==="mcp__t3-code__orchestrator_capabilities") return result({parentThreadId:actor,inheritedProviderInstanceId:instance,
      inheritedModel:model,runtimeMode:"full-access",features:{cancellation:true,appOwnedSubagents:true},
      providers:[{providerInstanceId:instance,driverKind:"pi",canRunChildTask:true,
        models:[{id:model,options:[{id:"thinking",values:["xhigh"]}]}]}]});
    assert.equal(tool,"mcp__t3-code__delegate_task");
    assert.deepEqual(args.target,{providerInstanceId:instance,model,options:{thinking:"xhigh"}});
    const taskId="delegated-task:"+encodeURIComponent(":delegate-task:"+args.clientRequestId);
    insert("threads","child",pid,instance,"full-access",null,null,"worker",{id:"child",projectId:pid,activeProviderThreadId:"worker",worktreePath:cwd,
      modelSelection:selection,lineage:{relationshipToParent:"subagent",parentThreadId:actor},forkedFrom:{nodeId:taskId}});
    insert("provider_threads","child","worker","pi",null,instance,{nativeThreadRef:{driver:"pi",strength:"strong",nativeId:child.getSessionFile()}});
    insert("runs","child","job","worker",instance,"running",1,{userMessageId:"opening",modelSelection:selection});
    insert("messages","child","job","user","opening",{createdBy:"agent",creationSource:"mcp",senderThreadId:actor,text:args.task});
    insert("subagents",actor,"child","run",taskId,instance,"app_owned","pi",{...thread,id:taskId,title:args.title,prompt:args.task,
      model,modelSelection:selection,driver:"pi",origin:"app_owned",createdBy:"agent",parentNodeId:"root",runId:"run",
      status:"running",childThreadId:"child",completionWake:"always"});
    insert("messages",actor,"run","user","notice",{creationSource:"server",text:notice(taskId),
      delegatedCompletion:{parentRunId:"run",taskIds:[taskId]}});
    return result({taskId,childNodeId:taskId,childThreadId:"child",model,providerInstanceId:instance,options:selection.options});
  };
  const event = {systemPrompt:"Fixture",systemPromptOptions:{skills:[],sections:{}}};
  for(const hook of before) {
    const out = hook(event,ctx);
    if(out?.systemPrompt) event.systemPrompt=out.systemPrompt;
  }
  assert.match(event.systemPrompt,/# Pi controls/);
  assert.doesNotMatch(event.systemPrompt,/# Pi lead|Project architect on Pi|Consult before each owner/);
  assert.match(tools.review.description,/Consult before each owner reply, question or update/);
  assert.doesNotMatch(event.systemPrompt,/For direct main delivery|For PR delivery/);
  const dispatch = await tools.execute.execute("check",input,ctx.signal,null,ctx);
  session.appendMessage({role:"toolResult",toolName:"execute",toolCallId:"check",...dispatch,isError:false,timestamp:5});
  const grant = dispatch.details, {request,taskId}=grant, store=new Handoff(request);
  assert.equal(grant.projectPin,shared?env.QQ_PI_PROJECT_PIN:undefined);
  assert.equal(store.read("snapshot").system,"Fixture");
  assert.equal(projection(grant,notice(taskId)).runId,"run");
  assert.throws(()=>projection(grant,"wrong delivery"));
  assert.throws(()=>projection({...grant,projectPin:"obsolete"}));
  if(shared){
    assert.throws(()=>route({...ctx,thinkingLevel:"high"}));
    assert.throws(()=>route({...ctx,sessionManager:child}));
    assert.throws(()=>projection({...grant,thread:"other"}));
  }
  await withdrawn(()=>assert.throws(()=>projection(grant,notice(taskId))));
  Object.assign(env,{T3CODE_THREAD_ID:"child",QQ_PI_REQUEST:request,QQ_PI_SEAT:"Shared"});delete env.QQ_PI_REVIEW;
  const worker = {...ctx,sessionManager:child};
  assert.throws(()=>bindMail(worker));
  before.length=0;
  await primary(api);
  assert.equal(hooks.input({source:"rpc",text:"Task\n\n"+grant.prompt},worker).text,"Check marker\n\nConstraints: read-only");
  const childPrompt = before.map(hook=>hook({systemPromptOptions:{}},worker)?.systemPrompt).filter(Boolean);
  assert.equal(childPrompt.length,1);
  assert.match(childPrompt[0],/^Fixture\n\nShared\n\[Architect\]/);
  assert.doesNotMatch(childPrompt[0],/Pi controls|Lead-only guidance|Project controls|For PR delivery/);
  assert.ok(active.includes("read") && !active.includes("write") && !active.includes("message"));
  if (shared) {
    const strength = db.prepare(`UPDATE ${tables}provider_threads SET payload_json=json_set(payload_json,'$.nativeThreadRef.strength',?) WHERE thread_id=?`);
    strength.run("weak",actor);assert.throws(()=>route(worker));strength.run("strong",actor);
    const canSend = () => trustedWorkspace(cwd,child.getSessionFile(),true);
    assert.ok(canSend());
    db.exec(`UPDATE ${tables}runs SET payload_json=json_remove(payload_json,'$.modelSelection.options') WHERE run_id='job'`);
    assert.equal(canSend(),false);
    db.prepare(`UPDATE ${tables}runs SET payload_json=json_set(payload_json,'$.modelSelection',json(?)) WHERE run_id='job'`).run(json(selection));
    assert.ok(canSend());
    for (const [table,where] of [["threads","thread_id='child'"],["subagents","child_thread_id='child'"]]) {
      db.exec(`UPDATE ${tables+table} SET payload_json=json_remove(payload_json,'$.modelSelection.options') WHERE ${where}`);
      if (table==="threads") assert.throws(()=>route(worker));
      assert.throws(()=>projection(grant));
      db.prepare(`UPDATE ${tables+table} SET payload_json=json_set(payload_json,'$.modelSelection',json(?)) WHERE ${where}`).run(json(selection));
    }
    assert.equal(route(worker).project,pid);
  }
  const call={toolName:"read",input:{path:"dirty"}};
  assert.equal(hooks.tool_call(call,worker),undefined);
  assert.equal(call.input.path,cwd+"/dirty");
  const read = await createReadTool(cwd).execute("marker",call.input);
  assert.equal(read.content[0].text,"Existing edits");
  hooks.message_end({message:{role:"toolResult",toolName:"read",toolCallId:"marker",...read,isError:false,timestamp:6}},worker);
  hooks.message_end({message:{role:"assistant",content:[{type:"text",text:"Marker confirmed."}],stopReason:"stop",timestamp:7}},worker);
  const returned=store.read("result-0");
  db.exec(`UPDATE ${tables}runs SET payload_json=json_set(payload_json,'$.delegatedCompletion.disposition','open') WHERE run_id='run';
    UPDATE ${tables}runs SET status='completed' WHERE run_id='job';
    UPDATE ${tables}subagents SET payload_json=json_set(payload_json,'$.status','completed');`);
  delete env.QQ_PI_REQUEST;env.T3CODE_THREAD_ID=actor;env.QQ_PI_REVIEW="1";
  const deliver = body => firstHook.message_end({message:{role:"user",content:body,timestamp:8}},ctx).message;
  assert.ok(deliver(notice(taskId)+" forged").qqOwnerHold);
  const delivery=deliver(notice(taskId));
  assert.equal(delivery.qqDelivery.digest,returned.receipt.digest);
  assert.match(delivery.content[0].text,/Marker confirmed/);
  session.appendMessage(delivery);
  const accepted=await tools.manage_execution.execute("review",{request,action:"accept",instruction:"Checked marker"},ctx.signal,null,ctx);
  assert.equal(accepted.details.acceptedOwner,grant.owner);
  Object.assign(env,{T3CODE_THREAD_ID:"child",QQ_PI_REQUEST:request});delete env.QQ_PI_REVIEW;
  db.exec(`UPDATE ${tables}runs SET status='running' WHERE run_id='job';
    UPDATE ${tables}subagents SET payload_json=json_set(payload_json,'$.status','running');`);
  await withdrawn(()=>assert.equal(hooks.tool_call(call,worker).block,true));
  const move = db.prepare(`UPDATE ${tables}threads SET payload_json=json_set(payload_json,'$.worktreePath',?) WHERE thread_id=?`);
  const sibling = cwd.replace("chosen branch","sibling");
  move.run(sibling,actor);
  assert.throws(()=>projection(grant));
  move.run(sibling,"child");
  assert.throws(()=>projection(grant));
  assert.equal(hooks.tool_call(call,worker).block,true);
  move.run(cwd,actor); move.run(cwd,"child");
  console.log("Scoped history + correction reopened. Signed dispatch, child read, server notice and acceptance verified. Withdrawn registration blocked dispatch, review, mail and child calls.");
}
db.close();
