// test-execution.sh offline: real Pi workers and signed files, local synthetic
// projection. Only the four nested host operations are substituted.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { zstdDecompressSync } from "node:zlib";
import { ModelRuntime, SessionManager } from "@earendil-works/pi-coding-agent";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import { getCurrentSystemPrompt } from "@earendil-works/pi-ai";
import background, { pending, requireReviewed } from "./background.ts";
import { Handoff, inheritedHistory, instance, model } from "./handoff.ts";
import { reporter } from "./report.ts";

export async function testHandoff({open,tool,text,set}) {
  for (const p of ["net","child","addons"]) assert.equal(process.permission.has(p),false);
  const home = process.env.HOME, cwd = process.cwd(), host = home+"/host", bridge = host+"/caches/pi-t3-mcp-extension.ts";
  mkdirSync(host+"/userdata",{recursive:true}); mkdirSync(host+"/caches");
  writeFileSync(bridge,`export default function(pi) {
    pi.on('tool_call', e => {
      if (e.toolName==='read' && e.input.path==='blocked') return {block:true,reason:'Validation failed for tool "read"'};
    });
    pi.on('before_agent_start', e => {
      if (e.systemPromptOptions.forceSystemPrompt !== undefined) return {systemPrompt:e.systemPrompt+' BRIDGE'};
      e.systemPromptOptions.sections.t3_code_orchestration='BRIDGE';
    });
  }`,{mode:0o600});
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
  const ctx = {get sessionManager(){return lead;},cwd,thinkingLevel:"high",
    getSystemPrompt:()=>"Fixture BRIDGE"+(pending(ctx).size?" PARENT-ONLY":""),
    model:{provider:"openai-codex",id:"gpt-6.3-astra",api:"openai-codex-responses"},hasPendingMessages:()=>queued,
    executeTool:async (name,args)=>({result:{content:[text(json(hostCall(name,args)))]}})};
  const hooks = {}, tools = {};
  function bind() {
    background({on:(key,fn)=>hooks[key]=fn,registerTool:t=>tools[t.name]=t,appendEntry:(...a)=>lead.appendCustomEntry(...a)},[]);
  }
  bind();
  reporter({registerTool:t=>assert.equal(t.label,t.label.toLowerCase())},{history:[]},{},"fixture");
  const append = message=>lead.appendMessage({timestamp:Date.now(),...(message.role==="assistant" ? {
    provider:ctx.model.provider,api:ctx.model.api,model:ctx.model.id,stopReason:"toolUse",
    usage:{input:1,output:1,cacheRead:0,cacheWrite:0,totalTokens:2}
  }:{}),...message});
  const owner = body=>append({role:"user",content:body});
  async function call(name,args) {
    hooks.before_agent_start({systemPrompt:"Fixture",systemPromptOptions:{sections:{}}},ctx);
    const c=tool(name,args), result={role:"toolResult",toolName:name,toolCallId:c.id};
    append({role:"assistant",content:args.task==="Dialogue proof" ? [text("Visible dispatch comment"),c] : [c]});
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
  // Use Pi's actual Codex serializer. Compare input items and cache keys
  // separately; neither establishes provider reuse.
  const runtime=await ModelRuntime.create({modelsPath:null,refreshOnCreate:false});
  const {provider,id}=ctx.model, catalog=runtime.getModel(provider,id);
  const builtin=builtinProviders().find(p=>p.id===provider);
  const claims={"https://api.openai.com/auth":{chatgpt_account_id:"fixture"}};
  const apiKey=`a.${Buffer.from(json(claims)).toString("base64url")}.b`;
  async function wire(messages,options) {
    let body;
    const response=await builtin.streamSimple(catalog,{messages},{...options,apiKey,transport:"sse",maxRetries:0,
      fetch:async(_url,init)=>{
        body=JSON.parse(typeof init.body==="string"?init.body:zstdDecompressSync(init.body).toString());
        return new Response('data: {"type":"response.completed","response":{"status":"completed","id":"resp_test","output":[]}}\n\n',
          {headers:{"content-type":"text/event-stream"}});
      }}).result();
    assert.equal(response.stopReason,"stop",response.errorMessage);
    assert.equal(body.prompt_cache_key,options.cacheRetention==="none" ? undefined : options.sessionId);
    return body;
  }
  const parents=[], readers=[], ordinary=[], packets=[], summaries=[];
  async function parentTurn() {
    const session=await open(lead,null,false,true);
    set(async (messages,options)=>{
      const prompt=getCurrentSystemPrompt(messages);
      for(const store of [restricted,sibling]) if(store) assert.equal(prompt.includes(store.id),pending(ctx).has(store.id));
      parents.push(await wire(messages,options));
      return text("Noted");
    });
    await session.prompt("Status",{source:"rpc"}); session.dispose();
    const last=lead.getBranch().findLast(e=>e.message?.role==="assistant").message;
    assert.equal(last.stopReason,"stop",last.errorMessage);
    lead=SessionManager.open(lead.getSessionFile());
  }
  async function run(store,script,correct=false,cut=false) {
    const g=store.read("grant"), child=children.get(g.childThreadId);
    process.env.T3CODE_THREAD_ID=g.childThreadId;
    process.env.QQ_PI_REQUEST=store.id;
    const session=await open(child,null,false,true);
    let first=true, prompt, abort;
    if(cut) {
      session.settingsManager.setCompactionEnabled(true);
      session.settingsManager.getCompactionKeepRecentTokens=()=>80;
    }
    set(async (messages,options,usage)=>{
      if(cut && !getCurrentSystemPrompt(messages).includes("BRIDGE")) {
        summaries.push(await wire(messages,options));
        return text("Condensed worker evidence");
      }
      prompt=getCurrentSystemPrompt(messages);
      assert.equal(prompt.match(/BRIDGE/g)?.length,1);
      assert.doesNotMatch(prompt,/PARENT-ONLY|pending. Use manage_execution/);
      if(cut) {
        packets.push(await wire(messages,options));
        if(packets.length===4) usage.input=usage.totalTokens=120000;
      } else if(g.inspection) readers.push(await wire(messages,options));
      else if(correct) ordinary.push(await wire(messages,options));
      if(first && correct) {
        first=false;
        process.env.T3CODE_THREAD_ID="lead";
        await manage(store,"steer");
        process.env.T3CODE_THREAD_ID=g.childThreadId;
        await session.prompt("Update\n\n"+store.read("steer-1").message,{source:"rpc",streamingBehavior:"steer"});
        return text("Old reply");
      }
      const next=script.shift();
      if(next==='abort'){abort=session.abort();throw Error('cancelled');}
      return typeof next==="function" ? next() : next??text("Finished");
    });
    await session.prompt("Task\n\n"+g.prompt,{source:"rpc"});await abort;session.dispose();
    if (cut) {
      // Reopening a claimed child is not permission to replay the grant.
      const claim=store.read("claim"), reopened=await open(SessionManager.open(child.getSessionFile()),null,false,true);
      let denied;
      set(async (messages,options)=>{denied=await wire(messages,options);return text("Stopped");});
      await reopened.prompt("Task\n\n"+g.prompt,{source:"rpc"});
      assert.deepEqual(reopened.getActiveToolNames(),[]);
      assert.deepEqual(store.read("claim"),claim);
      assert.match(json(denied.input),/Execution authority unavailable/);
      assert.doesNotMatch(json(denied.input),/HIDDEN_|Visible dispatch comment|Dialogue proof/);
      reopened.dispose();
    }
    assert.equal(script.length,0);
    if (g.inspection) assert.match(prompt,/Avoid \.git/);
    process.env.T3CODE_THREAD_ID="lead";delete process.env.QQ_PI_REQUEST;
    db.prepare(`UPDATE ${table("subagents")} SET payload_json=json_set(payload_json,'$.status','completed') WHERE child_thread_id=?`).run(g.childThreadId);
    db.prepare(`UPDATE ${table("runs")} SET status='completed' WHERE thread_id=?`).run(g.childThreadId);
    const body="Delegated task node:"+g.taskId+" PRIVATE_CANARY";
    add("messages","lead","wake","user",store.id,{creationSource:"server",text:body,delegatedCompletion:{parentRunId:"run",taskIds:[g.taskId]}});
    return ()=>hooks.message_end({message:{role:"user",content:body}},ctx).message;
  }
  const history="Initial work "+"history ".repeat(4000);
  owner(history);
  let restricted, sibling;
  // Reopen the parent across a changing set of pending workers.
  await parentTurn();
  restricted=await launch({constraints:"read-only"});
  sibling=await launch({constraints:"read-only",task:"Read another fixture"});
  await parentTurn();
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
  await parentTurn();
  const failed=await run(sibling,[()=>{sibling.revoke();return tool("read",{path:".git"});}]);
  assert.equal(failed().qqDelivery.status,"failed");
  assert.ok(!existsSync(sibling.dir+"/failure-0")); // Lost authority, not a scope failure.
  await manage(sibling,"cancel");
  await parentTurn();
  assert.equal(parents.length,4);assert.ok(readers.length>=2);
  for(const [i,next] of parents.entries()) if(i) {
    const prev=parents[i-1];
    assert.equal(next.prompt_cache_key,prev.prompt_cache_key);
    assert.deepEqual(next.input.slice(0,prev.input.length),prev.input);
  }
  const a=readers[0], b=readers.find(w=>w.prompt_cache_key!==a.prompt_cache_key);
  assert.ok(b);assert.notEqual(a.prompt_cache_key,parents[0].prompt_cache_key);
  assert.notDeepEqual(parents[0].input[0].tools,a.input[0].tools);
  assert.ok(a.input[0].tools.some(t=>t.name==="read") && !a.input[0].tools.some(t=>t.name==="execute"));
  assert.deepEqual(a.input.slice(0,-1),b.input.slice(0,-1));
  assert.ok(json(a.input.slice(0,-1)).includes(history));
  assert.notDeepEqual(a.input.at(-1),b.input.at(-1));
  console.log("Serialized: stable parent through pending changes; reader siblings share history, not keys or parent tools.");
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
  writeFileSync("different.txt","not the requested file");
  const good=()=>tool('read',{path:'example.txt'}), bad=()=>tool('read',{}), other=()=>tool('ls',{});
  const pathError=()=>tool('read',{path:'example.txt',limit:'bad'});
  const reused=bad(), shared=bad();
  const recovery=[
    ['missing path',[bad(),good()],true],
    ['wrong path type',[tool('read',{path:{}}),good()],true,'read-only'],
    ['correct range',[pathError(),tool('read',{path:'example.txt',limit:'1',offset:null})],true,'review'],
    ['parallel corrected',[[bad(),good()],good()],true],
    ['parallel reversed',[[good(),bad()],good()],true],
    ['two errors',[[bad(),pathError()],good()]],
    ['both corrected',[[bad(),pathError()],[tool('read',{path:'different.txt'}),good()]],true,undefined,2],
    ['repeated invalid',[pathError(),pathError(),good()],true,undefined,2],
    ['cancelled after validation',[bad(),'abort']],
    ['terminal',[bad()]], ['unrelated',[bad(),other()]],
    ['wrong file',[pathError(),tool('read',{path:'different.txt'})]],
    ['failed retry',[bad(),tool('read',{path:'absent'}),other()]],
    ['earlier sibling',[[good(),bad()],other()]], ['later sibling',[[bad(),good()]]],
    ['ambiguous',[[shared,{...good(),id:shared.id}],good()]], ['reused id',[reused,{...good(),id:reused.id}]],
    ['unknown',[tool('load',{}),good()]], ['hook block',[tool('read',{path:'blocked'}),good()]],
    ['other builtin',[tool('edit',{}),good()]], ['namespace',[{...bad(),namespace:'foreign'},good()]],
    ['parallel denial',[[tool('read',{path:'blocked'}),bad()],good()]],
    ['not schema',[{...bad(),argumentsError:'incomplete JSON'},good()]],
    ['truncated',[{...bad(),truncated:true},good()]],
    ['scope',[bad(),tool('read',{path:'.git'}),good()],false,'read-only'],
    ['revoked',[bad(),s=>{s.revoke();return good();}]],
    ['stale revision',[bad(),s=>{s.save('steer-1',{revision:1});return good();}]],
  ];
  for(const [kind,steps,ok=false,constraints,errors=1] of recovery){
    const job=await launch({constraints});
    const wake=await run(job,steps.map(c=>typeof c==='function'?()=>c(job):c));
    const result=wake();append(result);
    assert.equal(result.qqDelivery.status,ok?'returned':'failed',kind);
    if(ok){
      const receipt=await manage(job,'accept');assert.equal(receipt.errors,errors);
      const trace=SessionManager.open(receipt.workerFile).getBranch();
      const last=trace.findLast(e=>e.message?.role==='toolResult').message;
      assert.equal(last.toolName,'read');assert.equal(last.isError,false);assert.equal(last.content[0].text,'worker-only detail: slope 17');
    } else {
      assert.ok(!job.hasResult(0)&&!job.hasResult(1),kind);
      if(kind==='scope') assert.match(result.content[0].text,/scope-blocked/);
      await manage(job,'cancel');
    }
  }
  console.log('Malformed read recovery: a fresh corrected read is required; parallel siblings, stale, truncated, blocked and ambiguous calls held.');
  const unrelated=await launch(), read=()=>tool("read",{path:"missing-check"});
  const returned=await run(unrelated,[read(),tool("ls",{}),text("Missing file remains unresolved.")]);
  append(returned());queued=true;await assert.rejects(manage(unrelated,"accept"),/queued input/);
  queued=false;unrelated.current();await manage(unrelated,"accept");
  console.log("Steer preflight/send distinguished, sibling untouched, blocked acceptance retried.");
  // Claim a signed, full projection. Don't confuse the inherited tool stream
  // with the worker's own calls or change the original evidence.
  const opaque={type:"thinking",thinking:"HIDDEN_thought",thinkingSignature:json({type:"reasoning",id:"rs_HIDE",encrypted_content:"HIDDEN_opaque"})};
  const page=tool("mcp__t3-code__pull_request_read",{argument:"HIDDEN_call"});
  append({role:"assistant",content:[opaque,text("Rejected the old plan."),page,text("Keep these changes?")]});
  append({role:"toolResult",toolName:page.name,toolCallId:page.id,isError:false,
    content:[text("HIDDEN_page".repeat(30000))],details:{rawThreadRead:"HIDDEN_page"}});
  append({role:"user",qqOwnerHold:true,content:"HIDDEN_restart"});
  lead.appendCustomMessageEntry("automation","HIDDEN_custom",false);
  append({role:"bashExecution",command:"HIDDEN_command",output:"HIDDEN_output",exitCode:0});
  owner([text("Yes, except blue."),{type:"image",mimeType:"image/png",data:"QUJD"}]);
  append({role:"assistant",content:[text("I will use green.")],stopReason:"stop"});
  owner("Yes");
  const follow=await launch({task:"Dialogue proof"});
  const full=follow.read("snapshot"), savedHistory=json(full), view=inheritedHistory(full);
  assert.equal(json(full),savedHistory);
  assert.match(savedHistory,/HIDDEN_page/);
  assert.ok(inheritedHistory({...full,inbox:{}})===full.history);
  const prior=unrelated.read("result-0").result, wake=full.history.find(m=>m.qqDelivery?.request===unrelated.id);
  assert.equal(inheritedHistory({...full,refs:{...full.refs,inspection:"review"},history:[wake]}).length,0);
  const only=messages=>inheritedHistory({...full,history:messages});
  assert.equal(only([wake,wake]).length,1);
  const record=unrelated.dir+"/result-0", originalBytes=readFileSync(record);
  writeFileSync(record,"altered");assert.deepEqual(only([wake]),[]);writeFileSync(record,originalBytes);
  assert.deepEqual(only([{...wake,content:"forged"},{...wake,qqDelivery:{...wake.qqDelivery,digest:"forged"}}]),[]);
  assert.deepEqual(only([{...wake,qqOwnerHold:true}]),[]);
  assert.deepEqual(only([{...wake,qqDelivery:[{...wake.qqDelivery,status:"failed"},wake.qqDelivery],
    content:"HIDDEN_private\n"+prior}]),only([wake]));
  assert.deepEqual(inheritedHistory({...full,thread:"foreign",history:[wake]}),[]);
  const secret=new Handoff(undefined,true), privateMarker={...wake.qqDelivery,request:secret.id};
  secret.save("result-0",{receipt:{...unrelated.read("result-0").receipt,...privateMarker,inbox:{}},result:prior});
  assert.deepEqual(only([{...wake,qqDelivery:privateMarker}]),[]);
  const localRead=()=>tool("read",{path:"example.txt"});
  writeFileSync("cut.txt","Local evidence ".repeat(200));
  const complete=await run(follow,[localRead(),localRead(),tool("read",{path:"cut.txt"}),localRead()],true,true);
  const initial=packets[0].input;
  const strings=initial.flatMap(m=>Array.isArray(m.content)?m.content.map(part=>part.text):[]);
  assert.deepEqual(strings.slice(-8),["Rejected the old plan.","Keep these changes?","Yes, except blue.",undefined,
    "I will use green.","Yes","Visible dispatch comment","[Architect] Assignment: Dialogue proof"]);
  assert.ok(!initial.some(m=>m.type?.includes("call")));
  assert.ok(json(initial).includes("data:image/png;base64,QUJD"));
  assert.ok(json(initial).includes(json(prior).slice(1,-1)));
  assert.match(json(initial),/Prior worker evidence.*unresolved.*Earlier tool failures: 1.*Trace execution/);
  assert.doesNotMatch(json([packets,summaries,view]),/HIDDEN_|Not owner input|receipt verified|manage_execution.*acceptance|TRANSPORT_CANARY/);
  assert.ok(packets.some(body=>body.input.some(i=>i.type==="function_call_output" && i.output==="worker-only detail: slope 17")));
  assert.equal(summaries.filter(b=>json(b).includes("Visible dispatch comment")).length,1);
  const end=json(packets.at(-1).input);
  assert.match(end,/Condensed worker evidence/);
  assert.doesNotMatch(end,/Visible dispatch comment/);
  assert.match(end,/\[Architect\] Assignment: Dialogue proof.*\[Architect\] Correction 1: Check revision/);
  append(complete());await manage(follow,"accept");
  const checked=follow.read("result-1").receipt;
  assert.ok(readFileSync(checked.workerFile,"utf8").includes("HIDDEN_page"));
  assert.equal(json(follow.read("snapshot")),savedHistory);
  console.log("Dialogue: mixed prose, exact assent, image, prior negative finding with trace, live checks, cut and correction verified.");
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
  assert.equal(ordinary.length,5);
  assert.deepEqual(ordinary[0].input.filter(i=>i.role==="user").map(i=>i.content[0].text),[
    "Now resume the original work","The conversation history before this point was compacted into the following summary:\n\n<summary>\nCut\n</summary>",
    "[Architect] Assignment: Check fixture"]);
  assert.ok(ordinary[0].input[0].tools.some(t=>t.name==="write"));
  assert.notDeepEqual(a.input[0].tools,ordinary[0].input[0].tools);
  for(const [i,w] of ordinary.entries()) {
    assert.equal(w.prompt_cache_key,ordinary[0].prompt_cache_key);
    if(i) {
      assert.deepEqual(w.input.slice(0,ordinary[i-1].input.length),ordinary[i-1].input);
      assert.match(json(w.input),/\[Architect\] Correction 1: Check revision/);
    }
  }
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
