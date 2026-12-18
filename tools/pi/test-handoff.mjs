// test-execution.sh offline: real Pi workers and signed files, local synthetic
// projection. Only the four nested host operations are substituted.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { getCurrentSystemPrompt } from "@earendil-works/pi-ai";
import background, { pending, requireReviewed } from "./background.ts";
import { Handoff, instance, model } from "./handoff.ts";
import { reporter } from "./report.ts";

export async function testHandoff({open,tool,text,set}) {
  for (const p of ["net","child","addons"]) assert.equal(process.permission.has(p),false);
  const home = process.env.HOME, cwd = process.cwd(), host = home+"/host", bridge = host+"/caches/pi-t3-mcp-extension.ts";
  mkdirSync(host+"/userdata",{recursive:true}); mkdirSync(host+"/caches");
  writeFileSync(bridge,"export default function() {}",{mode:0o600});
  Object.assign(process.env,{T3CODE_HOME:host,T3_PI_MCP_EXTENSION_PATH:bridge,T3CODE_THREAD_ID:"lead",
    QQ_PI_PROJECT_ID:"fixture",QQ_PI_EFFORT:"high"});
  const db = new DatabaseSync(host+"/userdata/statev2.sqlite"), json = JSON.stringify;
  const selection = {instanceId:instance,model,options:[{id:"thinking",value:"high"}]};
  const table = name => "orchestration_v2_projection_"+name;
  for (const [name,fields] of Object.entries({
    subagents:"thread_id,child_thread_id,run_id,subagent_id", threads:"thread_id,project_id,provider_instance_id,runtime_mode,deleted_at,archived_at",
    runs:"thread_id,run_id,provider_thread_id,status,ordinal INTEGER", messages:"thread_id,run_id,role,message_id",
    provider_threads:"thread_id,provider_thread_id",
  })) db.exec(`CREATE TABLE ${table(name)} (${fields},payload_json)`);
  const add = (name,...args) => db.prepare(`INSERT INTO ${table(name)} VALUES (${args.map(()=>"?")})`)
    .run(...args.map(a=>a && typeof a==="object" ? json(a) : a));
  const children = new Map();
  let lead = SessionManager.create(cwd,home+"/linked"), sent = 0, lose = false, queued = false;
  const thread = (id,data,manager) => {
    add("threads",id,"fixture",instance,"full-access",null,null,{...data,modelSelection:selection});
    add("provider_threads",id,id,{nativeThreadRef:{nativeId:manager.getSessionFile()}});
  };
  thread("lead",{activeProviderThreadId:"lead"},lead);
  add("runs","lead","run","lead","completed",1,{rootNodeId:"root",delegatedCompletion:{disposition:"open"}});
  add("runs","lead","wake","lead","running",2,{});
  function hostCall(name,args) {
    if (name.endsWith("orchestrator_capabilities")) return {parentThreadId:"lead",inheritedProviderInstanceId:instance,
      inheritedModel:model,runtimeMode:"full-access",features:{cancellation:true,appOwnedSubagents:true},
      providers:[{providerInstanceId:instance,driverKind:"pi",canRunChildTask:true,models:[{id:model,options:[{id:"thinking",values:["high"]}]}]}]};
    if (name.endsWith("task_cancel")) return args;
    if (name.endsWith("t3_thread_send")) {
      sent++;
      if (lose) throw Error("TRANSPORT_CANARY");
      const {threadId,message,clientRequestId} = args, messageId = "message:mcp:fixture:thread-send:"+clientRequestId;
      add("messages",threadId,threadId,"user",messageId,{createdBy:"agent",creationSource:"mcp",senderThreadId:"lead",text:message});
      return {threadId,messageId,delivery:"steered"};
    }
    assert.ok(name.endsWith("delegate_task"));
    const id = "child"+children.size, taskId = "delegated-task:"+encodeURIComponent(":delegate-task:"+args.clientRequestId);
    const child = SessionManager.create(cwd,home+"/children");
    children.set(id,child);
    thread(id,{id,lineage:{parentThreadId:"lead",relationshipToParent:"subagent"},forkedFrom:{nodeId:taskId}},child);
    add("runs",id,id,id,"running",1,{userMessageId:id});
    add("messages",id,id,"user",id,{createdBy:"agent",creationSource:"mcp",senderThreadId:"lead",text:args.task});
    add("subagents","lead",id,"run",taskId,{id:taskId,origin:"app_owned",createdBy:"agent",parentNodeId:"root",runId:"run",
      modelSelection:selection,driver:"pi",threadId:"lead",childThreadId:id,providerInstanceId:instance,model,
      title:args.title,prompt:args.task,completionWake:"always",status:"running"});
    return {model,providerInstanceId:instance,options:selection.options,taskId,childNodeId:taskId,childThreadId:id};
  }
  const ctx = {get sessionManager(){return lead;},cwd,thinkingLevel:"high",getSystemPrompt:()=>"Fixture",
    model:{provider:"openai-codex",id:"gpt-6.3-astra",api:"openai-codex-responses"},hasPendingMessages:()=>queued,
    executeTool:async (name,args)=>({result:{content:[text(json(hostCall(name,args)))]}})};
  const hooks = {}, tools = {};
  function bind() {
    background({on:(key,fn)=>hooks[key]=fn,registerTool:t=>tools[t.name]=t,appendEntry:(...a)=>lead.appendCustomEntry(...a)},[]);
  }
  bind();
  reporter({registerTool:t=>assert.equal(t.label,t.label.toLowerCase())},{history:[]},{},"fixture");
  const append = message=>lead.appendMessage({timestamp:Date.now(),...message});
  const owner = body=>append({role:"user",content:body});
  async function call(name,args) {
    const c=tool(name,args), result={role:"toolResult",toolName:name,toolCallId:c.id};
    append({role:"assistant",content:[c]});
    try {
      const out=await tools[name].execute(c.id,args,undefined,undefined,ctx);
      append({...result,...out,isError:false});
      return out.details;
    } catch (e) {
      append({...result,isError:true,content:[text("failed")]}); throw e;
    } finally {hooks.turn_end();}
  }
  const launch = async (args={})=>new Handoff((await call("execute",{task:"Check fixture",...args})).request);
  const manage = (store,action)=>call("manage_execution",{action,request:store.id,instruction:"Check revision"});
  async function run(store,script,correct=false) {
    const g=store.read("grant"), child=children.get(g.childThreadId);
    process.env.T3CODE_THREAD_ID=g.childThreadId;
    process.env.QQ_PI_REQUEST=store.id;
    const session=await open(child,null,false,true);
    let first=true, prompt;
    set(async messages=>{
      prompt=getCurrentSystemPrompt(messages);
      if(first && correct) {
        first=false;
        process.env.T3CODE_THREAD_ID="lead";
        await manage(store,"steer");
        process.env.T3CODE_THREAD_ID=g.childThreadId;
        await session.prompt("Update\n\n"+store.read("steer-1").message,{source:"rpc",streamingBehavior:"steer"});
        return text("Old reply");
      }
      const next=script.shift();
      return typeof next==="function" ? next() : next??text("Finished");
    });
    await session.prompt("Task\n\n"+g.prompt,{source:"rpc"});session.dispose();
    assert.equal(script.length,0);
    if (g.inspection) assert.match(prompt,/Avoid \.git/);
    process.env.T3CODE_THREAD_ID="lead";delete process.env.QQ_PI_REQUEST;
    db.prepare(`UPDATE ${table("subagents")} SET payload_json=json_set(payload_json,'$.status','completed') WHERE child_thread_id=?`).run(g.childThreadId);
    db.prepare(`UPDATE ${table("runs")} SET status='completed' WHERE thread_id=?`).run(g.childThreadId);
    const body="Delegated task node:"+g.taskId+" PRIVATE_CANARY";
    add("messages","lead","wake","user",store.id,{creationSource:"server",text:body,delegatedCompletion:{parentRunId:"run",taskIds:[g.taskId]}});
    return ()=>hooks.message_end({message:{role:"user",content:body}},ctx).message;
  }
  owner("Initial work");
  const restricted=await launch({constraints:"read-only"}), sibling=await launch({constraints:"read-only"});
  const scope=await run(restricted,[tool("read",{path:".git/config"})]);
  assert.match(scope().content[0].text,/without a verified receipt \(scope-blocked\)/);
  const generic=()=>assert.doesNotMatch(scope().content[0].text,/scope-blocked|PRIVATE|ENOENT|\.git|CANARY/);
  const file=restricted.dir+"/failure-0", proof=readFileSync(file);
  writeFileSync(file,"bad");generic();unlinkSync(file);generic();
  restricted.save("failure-0",{...JSON.parse(proof.toString().split("\n")[1]),reason:"PRIVATE_CANARY"});generic();
  writeFileSync(file,proof);restricted.save("result-0",{});generic();
  writeFileSync(restricted.dir+"/result-0","invalid");generic();unlinkSync(restricted.dir+"/result-0");
  const child=restricted.read("grant").childThreadId;
  const replace=path=>db.prepare(`UPDATE ${table("provider_threads")} SET payload_json=? WHERE thread_id=?`)
    .run(json({nativeThreadRef:{nativeId:path}}),child);
  replace("replaced");generic();replace(children.get(child).getSessionFile());
  const status=s=>db.prepare(`UPDATE ${table("runs")} SET status=? WHERE thread_id=?`).run(s,restricted.read("grant").childThreadId);
  status("interrupted");generic();status("completed");
  restricted.save("steer-1",{revision:1});generic();unlinkSync(restricted.dir+"/steer-1");
  restricted.revoke();generic();await manage(restricted,"cancel");
  const failed=await run(sibling,[()=>{sibling.revoke();return tool("read",{path:".git"});}]);
  assert.equal(failed().qqDelivery.status,"failed");
  assert.ok(!existsSync(sibling.dir+"/failure-0")); // Lost authority, not a scope failure.
  await manage(sibling,"cancel");
  const original=await launch(), notice=await run(original,[tool("read",{path:"missing-CANARY"})]);
  const m=notice();assert.match(m.content[0].text,/final-check-failed/);assert.doesNotMatch(m.content[0].text,/ENOENT|CANARY/);
  append(m);await assert.rejects(manage(original,"accept"),/No verified receipt/);assert.throws(()=>requireReviewed(ctx));
  await manage(original,"cancel");
  console.log("Only authorized scope and terminal error labels; tamper, invalid result, stale revision, interruption, revocation, adoption and publication held.");
  const kept=await launch({constraints:"read-only"});
  for (const uncertain of [false,true]) {
    const target=await launch(); queued=!uncertain;lose=uncertain;
    await assert.rejects(manage(target,"steer"),uncertain?/Correction delivery uncertain\. Execution revoked/:/Correction not sent\. Execution revoked/);
    assert.throws(()=>target.current());kept.current();assert.equal(sent,Number(uncertain));
    queued=lose=false;await manage(target,"cancel");
  }
  await manage(kept,"cancel");
  const unrelated=await launch(), read=()=>tool("read",{path:"missing-check"});
  const returned=await run(unrelated,[read(),tool("ls",{})]);
  append(returned());queued=true;await assert.rejects(manage(unrelated,"accept"),/queued input/);
  queued=false;unrelated.current();await manage(unrelated,"accept");
  console.log("Steer preflight/send distinguished, sibling untouched, blocked acceptance retried.");
  owner("Status only?");append({role:"assistant",content:[text("Not verified")]});
  const current=owner("Now resume the original work");
  lead.appendCompaction("Cut",null,999);lead=SessionManager.open(lead.getSessionFile());bind();
  for(const continues of ["abcdef","../badtarget","ffffffff-ffff-ffff-ffff-ffffffffffff"]) await assert.rejects(launch({continues}));
  process.env.T3CODE_THREAD_ID="other";
  await assert.rejects(launch({continues:original.id}));
  process.env.T3CODE_THREAD_ID="lead";
  const previous=original.dir+"/grant", saved=readFileSync(previous);writeFileSync(previous,"broken");
  await assert.rejects(launch({continues:original.id}));writeFileSync(previous,saved);
  const next=await launch({continues:original.id.slice(0,12)}), refs=next.read("snapshot").refs;
  assert.equal(refs.continues,original.id);assert.equal(refs.owner,current);assert.equal(next.read("grant").continues,original.id);
  const ok=await run(next,[read(),tool("write",{path:"missing-check",content:"fixed"}),read()],true);
  append(ok());const receipt=await manage(next,"accept");
  assert.equal(receipt.continues,original.id);assert.equal(receipt.revision,1);assert.equal(receipt.acceptedOwner,current);
  append({role:"assistant",content:[text("Reviewed")]});
  assert.equal(pending(ctx).size,0);assert.equal(requireReviewed(ctx).request,next.id);
  for(const [store,rev,check] of [[unrelated,0,"ls"],[next,1,"read"]]) {
    const {result,receipt}=store.read("result-"+rev);
    assert.equal(receipt.errors,1);assert.match(result,/Only a passing rerun/);
    const trace=SessionManager.open(receipt.workerFile).getBranch();
    const work=trace.slice(trace.findIndex(e=>e.customType==="qq.execution")+1);
    const calls=work.flatMap(e=>e.message?.role==="assistant"?e.message.content.filter(c=>c.type==="toolCall"):[]);
    assert.equal(calls[0].arguments.path,"missing-check");
    assert.equal(calls.at(-1).name,check);assert.equal(calls.at(-1).arguments.path===calls[0].arguments.path,check==="read");
    assert.ok(!existsSync(store.dir+"/failure-"+rev));
  }
  console.log("Current owner after cut/reopen, explicit prior attempt and revision 1 signed; same receipt caveat for unrelated ls and genuine passing reread.");
  db.close();
}
