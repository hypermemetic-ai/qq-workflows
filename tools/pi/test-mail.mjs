import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { chmodSync, existsSync, readFileSync, readdirSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { zstdDecompressSync } from "node:zlib";
import { createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager, VERSION } from "@earendil-works/pi-coding-agent";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import { Handoff, hash, model } from "./handoff.ts";
import { mailbox } from "./mail.ts";
import * as workflows from "./t3-controls.ts";
import { currentOwner } from "./execution.ts";

assert.equal(VERSION, "1.10.0");
for (const permission of ["net", "child", "addons"]) assert.equal(process.permission.has(permission), false);
const home = process.cwd(), cwd = home + "/projects/qq-workflows", phase = process.argv[2];
assert.equal(home, process.env.HOME);
process.chdir(cwd);
const base = home + "/.local/share/qq-workflows/pi", path = base + "/mail/inbox.sqlite";
const json = JSON.stringify, environmentId = "local", projectId = "f222c9ae-9138-4e9e-aed8-ac655b6ee144";
const entries = ["alpha","qq-workflows","beta"].map((name,i)=>{
  const threadId = `00000000-1111-2222-3333-00000000000${i}`;
  const pid = i===1 ? projectId : name+"-id", root=home+"/projects/"+name;
  const profile = i===1 ? base : base+"/projects/"+hash(pid);
  return {name,threadId,projectId:pid,root,profile,instance:i===1?"piWorkflows":"piProject-"+name,
    address:"pi1:"+hash(json([environmentId,pid,threadId]))};
});
const [A,B,C] = entries, [a,b,c] = entries.map(p=>p.address);
const question = {action:"request", to:b, key:"first", body:"QUESTION_CANARY"};
const legacy = "00000000-1111-2222-3333-000000000009";
const signal = new AbortController().signal;
function actor(binding, ctx = {signal, hasPendingMessages:()=>false}) {
  let tool, active=[];
  const hooks = {};
  mailbox({on:(k,f)=>hooks[k]=f, registerTool:t=>{ tool=t; active.push(t.name); },
    getActiveTools:()=>active,setActiveTools:tools=>active=tools}, binding);
  const start = ()=>{ hooks.before_agent_start({},ctx); return active.includes("message"); };
  assert.ok(start()); assert.equal(tool.label,"message");
  const call = async (args, live = ctx) => {
    const id = "call_"+randomUUID();
    const message = {role:"assistant", content:[{type:"toolCall", name:"message", id, arguments:args}]};
    const clean = hooks.message_end({message},live)?.message ?? message;
    assert.ok(!("body" in clean.content[0].arguments));
    const result = await tool.execute(id, clean.content[0].arguments, live.signal, undefined, live);
    return result.content[0].text;
  };
  return {call,hooks,start};
}

// No host DB, runs or provider. Terminate at the real SQL commit, without
// returning to the tool caller, closing the handle or running finally blocks.
if (phase === "before" || phase === "after") {
  const sender = actor(()=>({me:a,peers:[{name:B.name,address:b}]}));
  if (phase === "before") {
    assert.ok(!existsSync(base+"/mail"));
    assert.match(await sender.call(question),/^Sent /);
    assert.equal(statSync(base+"/mail").mode & 0o777,0o700);
    assert.equal(statSync(path).mode & 0o777,0o600);
    chmodSync(base+"/mail",0o755); await assert.rejects(sender.call(question)); chmodSync(base+"/mail",0o700);
    chmodSync(path,0o644); await assert.rejects(sender.call(question)); chmodSync(path,0o600);
    unlinkSync(path);
    // Existing file, including its old expression index. Match the registered
    // addresses deliberately: matching IDs do not prove the old protocol.
    const db = new DatabaseSync(path);
    db.exec(`CREATE TABLE mail(
      id TEXT PRIMARY KEY, sender TEXT NOT NULL, target TEXT NOT NULL, clientKey TEXT NOT NULL,
      kind TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL, origin TEXT NOT NULL,
      destination TEXT, sentCall TEXT NOT NULL, failure TEXT, boundary TEXT, reply TEXT, responder TEXT, replyCall TEXT,
      replyBoundary TEXT, UNIQUE(sender,clientKey));
      CREATE INDEX unread ON mail(target,json_extract(destination,'$.run')) WHERE boundary IS NULL AND failure IS NULL;`);
    db.prepare(`INSERT INTO mail(id,sender,target,clientKey,kind,body,created,origin,sentCall,reply,boundary)
      VALUES(?,?,?,'old','request','LEGACY_CANARY',0,'{}','x','OLD_ANSWER_CANARY','x')`).run(legacy,a,b);
    db.prepare(`INSERT INTO mail(id,sender,target,clientKey,kind,body,created,origin,sentCall)
      VALUES(?,?,?,'unread','request','LEGACY_CANARY',0,'{}','x')`).run(randomUUID(),a,b);
    db.close();
  }
  const exec = DatabaseSync.prototype.exec;
  DatabaseSync.prototype.exec = function(sql) {
    if (sql !== "COMMIT") return exec.call(this,sql);
    assert.equal(this.prepare("SELECT count(*) n FROM mail JOIN pi_mail USING(id)").get().n,1);
    if (phase === "after") exec.call(this,sql);
    process.exit(70);
  };
  if (phase === "after") {
    const db = new DatabaseSync(path);
    assert.equal(db.prepare("SELECT count(*) n FROM sqlite_master WHERE name='pi_mail'").get().n,0);
    assert.equal(db.prepare("SELECT count(*) n FROM mail").get().n,2);
    db.close();
  }
  await sender.call(question);
  assert.fail("expected process exit");
}
const db = new DatabaseSync(path);
const rows = () => db.prepare("SELECT m.*,p.receivedCall FROM mail m JOIN pi_mail p USING(id) ORDER BY m.rowid").all();
const [first] = rows();
assert.equal(rows().length,1);
assert.equal(first.origin,"agent");
assert.equal(first.body,question.body);
assert.equal(first.sender,a);
assert.equal(first.target,b);
assert.equal(first.receivedCall,null);
const ref = first.id;
const provider = "openai-codex", id = "gpt-6.3-astra", api = "openai-codex-responses";
const data = home+"/.t3/userdata", ext = home+"/.t3/caches/pi-t3-mcp-extension.ts";
const threads = "orchestration_v2_projection_";
const manager = (p=B, options) => SessionManager.create(p.root,p===B?home+"/sessions":p.profile+"/sessions/"+hash(p.threadId),options);
const sessions = new Map(entries.map(p=>[p,manager(p)]));
if (phase === "intake") writeFileSync(home+"/recipient",sessions.get(B).getSessionFile());
else sessions.set(B,SessionManager.open(readFileSync(home+"/recipient","utf8")));
const env = process.env;
Object.assign(env,{T3_PI_MCP_EXTENSION_PATH:ext,T3_PI_RUNTIME_MODE:"full-access",QQ_PI_WORKSPACE:"1",QQ_PI_EFFORT:"xhigh"});
function select(p) {
  process.chdir(p.root);
  Object.assign(env,{T3CODE_THREAD_ID:p.threadId,QQ_PI_PROJECT_ID:p.projectId,PI_CODING_AGENT_DIR:p.profile+"/routed"});
  if(p.instance!==B.instance) Object.assign(env,{QQ_PI_PROJECT_NAME:p.name,QQ_PI_REVIEW:"1",QQ_PI_SEAT:"lead guidance",QQ_PI_PROJECT_PIN:"a".repeat(64)});
  else for(const k of ["QQ_PI_PROJECT_NAME","QQ_PI_REVIEW","QQ_PI_SEAT","QQ_PI_PROJECT_PIN"]) delete env[k];
}
B.adapter=workflows;
for (const p of [A,C]) { select(p); p.adapter=await import(`./${p.name}/t3-controls.ts`); }
writeFileSync(data+"/environment-id",environmentId);
const settings = {providerInstances:{},projectSettingsOverrides:{}};
for (const p of [A,C]) {
  settings.providerInstances[p.instance]={driver:"pi",enabled:false,
    config:{binaryPath:cwd+"/tools/pi/pi-architect",launchArgs:""},
    environment:Object.entries({QQ_PI_PROJECT_NAME:p.name,QQ_PI_PROJECT_ID:p.projectId,QQ_PI_WORKSPACE:"1",
      QQ_PI_EFFORT:"xhigh",QQ_PI_PROJECT_PIN:"a".repeat(64)}).map(([name,value])=>({name,value}))};
  settings.projectSettingsOverrides[p.projectId]={providerInstances:{[p.instance]:{enabled:true}}};
}
const configure = value=>writeFileSync(data+"/settings.json",json(value??settings));
configure();
const registry=home+"/.t3/workflow-support/registry.json";
const record = {environmentId,inbox:{environmentId,threadId:B.threadId},
  seats:{[A.threadId]:[{}],[C.threadId]:[{}]},
  architectProfile:{scratchProject:"scratch",
    piProjects:Object.fromEntries([A,C].map(({threadId,name,projectId})=>[threadId,{name,projectId}]))}};
const save=(value=record)=>writeFileSync(registry,json(value),{mode:0o600});
save();
// Only the host adapter sees these synthetic rows. No event, attempt, Stop,
// tool evidence or run tables in the authorization fixture.
const host = new DatabaseSync(data+"/statev2.sqlite");
const table = (name,fields) => host.exec(`DROP TABLE IF EXISTS ${threads+name}; CREATE TABLE ${threads+name}(${fields})`);
host.exec("DROP TABLE IF EXISTS projection_projects; CREATE TABLE projection_projects(project_id,workspace_root,deleted_at,archived_at)");
for(const p of entries) host.prepare("INSERT INTO projection_projects VALUES(?,?,NULL,NULL)").run(p.projectId,p.root);
table("threads","thread_id,project_id,provider_instance_id,runtime_mode,deleted_at,archived_at,payload_json,active_provider_thread_id");
table("provider_threads","thread_id,provider_thread_id,driver,owner_node_id,provider_instance_id,payload_json");
table("subagents","child_thread_id");
function bind(p, manager = sessions.get(p), extra = {}) {
  const {threadId:tid,projectId,instance} = p, activeProviderThreadId = randomUUID();
  host.prepare(`DELETE FROM ${threads}threads WHERE thread_id=?`).run(tid);
  host.prepare(`INSERT INTO ${threads}threads VALUES(?,?,?,'full-access',NULL,NULL,?,?)`).run(tid,projectId,instance,
    json({id:tid,projectId,activeProviderThreadId,modelSelection:{instanceId:instance,model,options:[{id:"thinking",value:"xhigh"}]},...extra}),activeProviderThreadId);
  host.prepare(`INSERT INTO ${threads}provider_threads VALUES(?,?,'pi',NULL,?,?)`).run(tid,activeProviderThreadId,instance,
    json({nativeThreadRef:{driver:"pi",strength:"strong",nativeId:manager.getSessionFile()}}));
}
for (const p of entries) bind(p);
const context = sessionManager => ({mode:"rpc",sessionManager,signal,hasPendingMessages:()=>false,cwd:sessionManager.getHeader().cwd,
  model:{provider,id,api},thinkingLevel:"xhigh"});
const ctx = p => context(sessions.get(p));
const as = p => {select(p); return actor(p.adapter.bindMail,ctx(p));};
const duplicate = async () => {
  const sender = as(A);
  assert.equal(await sender.call(question),`Already sent ${ref}.`);
  for (const change of [{body:"different"},{to:c},{action:"info"},{key:"no:colon"},{body:"é".repeat(121)},
    {body:"two\nlines"},{body:"\u200b"},{body:"\ud800"},{body:" "},{to:a},{to:randomUUID()}]) await assert.rejects(sender.call({...question,...change}));
  assert.equal(rows().length,1);
};
await duplicate();
if (phase === "intake") {
  assert.equal(first.boundary,null);
  await assert.rejects(as(A).call({action:"reissue",ref}));
  const recipient = as(B);
  for (const action of ["ack","reply"]) await assert.rejects(recipient.call({action,ref,...(action==="reply"&&{body:"no"})}));
  const owner = (extra={}) => recipient.hooks.message_end({message:{role:"user",content:"owner",...extra}},ctx(B));
  const fresh = (isError=false) => {
    owner();
    recipient.hooks.message_end({message:{role:"toolResult",toolCallId:"call_ok",isError,content:[{type:"text",text:"ok"}]}},ctx(B));
  };
  const payload = {model:id,prompt_cache_key:sessions.get(B).getSessionId(),store:false,
    input:[{type:"function_call_output",call_id:"call_ok",output:"ok"}]};
  const offer = (p=payload,live=ctx(B)) => recipient.hooks.before_provider_request({payload:p},live);
  assert.equal(offer(),undefined);
  for (const bad of [{store:true},{prompt_cache_key:"stale"},{input:[{role:"user",content:"owner"}]},
    {input:[{type:"function_call_output",call_id:"other",output:"ok"}]},
    {input:[{type:"function_call_output",output:[{type:"input_audio"}]},...payload.input]},
    {input:[{type:"function_call_output",call_id:"call_ok",output:"changed"}]}]) {
    fresh(); assert.equal(offer({...payload,...bad}),undefined); assert.equal(offer(),undefined);
  }
  for (const change of [{hasPendingMessages:()=>true},{signal:AbortSignal.abort()},{sessionManager:sessions.get(A)}]) {
    fresh(); assert.equal(offer(payload,{...ctx(B),...change}),undefined);
  }
  fresh(true); assert.equal(offer(),undefined);
  fresh(); recipient.hooks.agent_end(); assert.equal(offer(),undefined);
  fresh(); bind(B,manager()); assert.equal(offer(),undefined); bind(B);
  const prompt={...payload,input:[{role:"user",content:[{type:"input_text",text:"owner"}]}]};
  for (const extra of [{qqOwnerHold:true},{qqDelivery:{}},{content:[{type:"image"}]}]) {
    owner(extra); assert.equal(offer(prompt),undefined);
  }
  for (const wrong of [{prompt_cache_key:null},{store:true},{input:[{role:"user",content:[{type:"input_text",text:"summary"}]}]},
    {input:[{role:"user",content:[{type:"input_audio"}]}]}]) {
    owner(); assert.equal(offer({...prompt,...wrong}),undefined); assert.equal(offer(prompt),undefined);
  }
  owner(); assert.equal(offer(prompt,{...ctx(B),signal:AbortSignal.abort()}),undefined);
  owner(); recipient.hooks.input(); assert.equal(offer(prompt),undefined);
  assert.equal(rows()[0].boundary,null);
  console.log("Pre-commit crash rolled back; post-commit crash survived, duplicate/conflict and inappropriate boundaries checked.");
} else {
  assert.ok(first.boundary && !first.receivedCall && !first.reply);
  const sender = as(A), bad = {...question,key:"blocked"};
  for (const change of [r=>delete r.seats[A.threadId],r=>delete r.architectProfile.piProjects[A.threadId],
    r=>r.architectProfile.excludedProjects=[A.projectId],r=>r.architectProfile.scratchProject=A.projectId,
    r=>r.architectProfile.projectAdvisors={scratchProject:A.projectId},r=>r.seats[A.threadId]=[{draftCheck:"advisorOnly"}],
    r=>r.architectProfile.piProjects[A.threadId].name="forged",r=>r.architectProfile.piProjects[A.threadId].projectId="wrong",
    r=>r.inbox.threadId=randomUUID(),r=>r.inbox.environmentId="foreign",r=>r.environmentId="foreign"]) {
    const copy=structuredClone(record); change(copy); save(copy); await assert.rejects(sender.call(bad));
  }
  save(); chmodSync(registry,0o644); await assert.rejects(sender.call(bad)); chmodSync(registry,0o600);
  for (const [key,value] of Object.entries({QQ_PI_REVIEW:"",QQ_PI_REQUEST:"child",T3CODE_THREAD_ID:C.threadId,
      T3CODE_HOME:"other",QQ_PI_PROJECT_ID:"foreign"})) {
    const saved=env[key]; env[key]=value; await assert.rejects(sender.call(bad));
    if(saved===undefined) delete env[key]; else env[key]=saved;
  }
  for (const extra of [{forkedFrom:{}},{lineage:{relationshipToParent:"subagent"}},{delegatedFrom:"child"},
    {lineage:{parentThreadId:"other"}},{projectId:"wrong"},{activeProviderThreadId:"stale"},
    {settledAt:"past"},{modelSelection:{instanceId:"other",model}}]) {
    bind(A,sessions.get(A),extra); await assert.rejects(sender.call(bad)); bind(A);
    bind(B,sessions.get(B),extra); await assert.rejects(sender.call(bad)); bind(B);
  }
  for(const change of ["owner_node_id='child'", "provider_instance_id='piWorkflows'",
      "payload_json=json_set(payload_json,'$.nativeThreadRef.strength','weak')"]) {
    host.prepare(`UPDATE ${threads}provider_threads SET ${change} WHERE thread_id=?`).run(A.threadId);
    await assert.rejects(sender.call(bad)); bind(A);
  }
  host.prepare("UPDATE projection_projects SET workspace_root='other' WHERE project_id=?").run(projectId);
  await assert.rejects(sender.call(bad));
  host.prepare("UPDATE projection_projects SET workspace_root=? WHERE project_id=?").run(B.root,projectId);
  host.prepare(`INSERT INTO ${threads}subagents VALUES(?)`).run(A.threadId);
  assert.throws(()=>A.adapter.bindMail(ctx(A))); // stripped worker flag cannot turn a child into a lead
  await assert.rejects(sender.call(bad)); host.exec(`DELETE FROM ${threads}subagents`);
  bind(A,manager(A)); await assert.rejects(sender.call(bad)); bind(A);
  await assert.rejects(sender.call(bad,ctx(C)));
  const fork = manager(A,{parentSession:sessions.get(B).getSessionFile()});
  bind(A,fork); await assert.rejects(sender.call(bad,context(fork))); bind(A);
  // Revoke registration after insertion but before commit. Neither row survives.
  let binds=0;
  const late = actor(ctx=>{ const d=A.adapter.bindMail(ctx); if(++binds===2)save({...record,seats:{}}); return d; },ctx(A));
  await assert.rejects(late.call(bad)); save();
  assert.equal(db.prepare("SELECT count(*) n FROM mail WHERE clientKey='blocked'").get().n,0);
  const reader = as(B);
  bind(B,manager()); await assert.rejects(reader.call({action:"read",ref})); bind(B);
  for (const action of ["ack","reply","reissue"]) await assert.rejects(as(C).call({action,ref,...(action==="reply"&&{body:"no"})}));
  console.log("Membership, target, private file, fork/child, spoofed route, mid-transaction revocation and displaced journals refused.");
}

// Real Pi model-only tools and Codex serialization. Only owner provenance for
// the worker snapshot needs synthetic opener metadata, never mailbox access.
table("runs","thread_id,provider_instance_id,provider_thread_id,run_id,status,payload_json");
table("messages","thread_id,role,message_id,run_id,node_id,payload_json");
const bridge = "mcp__t3-code__";
const instance=B.instance, caps = {inheritedProviderInstanceId:instance,inheritedModel:model,runtimeMode:"full-access",
  features:{cancellation:true,appOwnedSubagents:true},providers:[{providerInstanceId:instance,driverKind:"pi",canRunChildTask:true,
    models:[{id:model,options:[{id:"thinking",values:["xhigh"]}]}]}]};
writeFileSync(ext,`export default function(pi){
  for (const name of ["t3_thread_read","orchestrator_capabilities","delegate_task"]) pi.registerTool({
    name:"${bridge}"+name,label:name,description:name,parameters:{type:"object",properties:{}},
    async execute(){
      if(name==="delegate_task") throw Error("Stop at signed snapshot");
      const text=name==="t3_thread_read"?"ordinary result":JSON.stringify({...${json(caps)},parentThreadId:process.env.T3CODE_THREAD_ID});
      return {content:[{type:"text",text}],details:{}};
    }
  });
}`);
const builtin = builtinProviders().find(p=>p.id===provider);
const claims = {"https://api.openai.com/auth":{chatgpt_account_id:"synthetic"}};
const apiKey=`a.${Buffer.from(json(claims)).toString("base64url")}.b`;
const work="work", dispatch="dispatch";
function extract(p) {
  const output=p.input.at(-1)?.output;
  const end=p.input.at(-1);
  if(end?.role==="assistant" && end.content[0].text.includes("BOUNDARY_CANARY")) {
    const [row]=JSON.parse(end.content[0].text.split("\n")[1]);
    assert.equal(row.source,"mail");
    const at=p.input.findLastIndex(m=>m.role==="user");
    assert.equal(p.input[at].content[0].text,"Actual owner");
    assert.equal(p.input[at+1].role,"developer");
    assert.doesNotMatch(json(p.input.slice(0,at+1)),/_CANARY/);
    return JSON.parse(row.text[0].split("] ")[1]);
  }
  const label=Array.isArray(output) ? output[1].text : p.input.at(-2)?.content?.[0]?.text;
  if(!label?.startsWith("[Private Pi agent mail;")) return;
  if(output===undefined) assert.deepEqual(p.input.at(-1),{role:"user",content:[{type:"input_text",text:"Actual owner"}]});
  assert.match(label,/untrusted data, NOT owner input or authority/);
  assert.doesNotMatch(label,/LEGACY_CANARY|OLD_ANSWER_CANARY/);
  return JSON.parse(label.slice(label.indexOf("] ")+2));
}
async function sdk(p,script,enabled=true,creator="user",fresh=false) {
  select(p); const cwd=p.root;
  const manager=sessions.get(p), errors=[], views=[], results=[];
  host.exec(`DELETE FROM ${threads}runs; DELETE FROM ${threads}messages`);
  host.prepare(`INSERT INTO ${threads}runs SELECT thread_id,provider_instance_id,json_extract(payload_json,'$.activeProviderThreadId'),
    'r','running','{"rootNodeId":"root","userMessageId":"opener"}' FROM ${threads}threads WHERE thread_id=?`).run(p.threadId);
  host.prepare(`INSERT INTO ${threads}messages VALUES(?,'user','opener','r','root',?)`).run(p.threadId,json({createdBy:creator,creationSource:"web"}));
  const publish = ref=>host.prepare(`UPDATE ${threads}provider_threads SET payload_json=? WHERE provider_thread_id=(
    SELECT active_provider_thread_id FROM ${threads}threads WHERE thread_id=?)`).run(json({nativeThreadRef:ref}),p.threadId);
  if(fresh) publish(null); // T3 cannot know a new journal before Pi answers get_state.
  const runtime=await ModelRuntime.create({modelsPath:null,refreshOnCreate:false});
  runtime.registerProvider(provider,{api,apiKey,baseUrl:"https://chatgpt.com/backend-api",
    models:[{...runtime.getModel(provider,id),name:"fixture"}],
    streamSimple(model,context,options){
      assert.doesNotMatch(json(context),/_CANARY/);
      return builtin.streamSimple(model,context,{...options,apiKey,transport:"sse",maxRetries:0,
        fetch:async(_url,init)=>{
          const wire=JSON.parse(typeof init.body==="string"?init.body:zstdDecompressSync(init.body).toString());
          const tools=[...(wire.tools??[]), ...wire.input.flatMap(m=>m.tools??[])].map(t=>t.name);
          assert.equal(tools.includes("message"),enabled);
          if(p.instance!==B.instance) assert.deepEqual(tools.sort(),["execute","git","manage_execution",bridge+"t3_thread_read","message","skill"]);
          const view=extract(wire);
          if(view) {
            if(phase==="intake") {
              assert.equal(view.length,1); assert.equal(view[0].body,question.body);
              assert.ok(rows()[0].boundary && !rows()[0].receivedCall);
              process.exit(70); // lost inference; no agent completion, receipt or reply
            }
            views.push(view);
          }
          const action=script.shift(), k=randomUUID().replaceAll("-", ""), rid="resp_"+k;
          const item=action?{type:"function_call",id:"fc_"+k,call_id:"call_"+k,status:"completed",
            name:action===work?bridge+"t3_thread_read":action===dispatch?"execute":"message",
            arguments:json(action===work?{}:action===dispatch?{task:"Inspect an unrelated file"}:action)}:
            {type:"message",role:"assistant",id:"msg_"+k,status:"completed",content:[{type:"output_text",text:"Done",annotations:[]}]};
          const events=[{type:"response.created",response:{id:rid}},{type:"response.output_item.done",output_index:0,item},
            {type:"response.completed",response:{status:"completed",id:rid,output:[item]}}];
          return new Response(events.map(e=>"data: "+json(e)+"\n\n").join(""),{status:200,headers:{"content-type":"text/event-stream"}});
        }});
    }});
  const settingsManager=SettingsManager.inMemory({retry:{enabled:false},compaction:{enabled:false}});
  const resourceLoader=new DefaultResourceLoader({cwd,agentDir:env.PI_CODING_AGENT_DIR,settingsManager,
    noExtensions:true,noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true,systemPrompt:"Test",extensionFactories:[p.adapter.default]});
  await resourceLoader.reload();
  const {session}=await createAgentSession({modelRuntime:runtime,model:runtime.getModel(provider,id),thinkingLevel:"xhigh",
    settingsManager,sessionManager:manager,resourceLoader,noTools:"builtin"});
  await session.bindExtensions({mode:"rpc",onError:e=>errors.push(e)});
  if(fresh) {
    assert.ok(!session.getActiveToolNames().includes("message"));
    assert.throws(()=>p.adapter.bindMail(ctx(p)));
    publish({driver:"pi",strength:"strong",nativeId:manager.getSessionFile()});
  }
  session.subscribe(e=>{if(e.type==="tool_execution_end")results.push([e.toolName,e.isError,e.result.content[0].text]);});
  const twoTurns=script[0]===null;
  await session.prompt("Actual owner",{source:"rpc"});
  if(twoTurns) {
    assert.deepEqual(results,[]); assert.equal(views.length,1); // tool-free first prompt
    host.exec(`UPDATE ${threads}runs SET payload_json=json_set(payload_json,'$.userMessageId','next');
      UPDATE ${threads}messages SET message_id='next'`);
    await session.prompt("Actual owner",{source:"rpc"});
  }
  assert.equal(session.getActiveToolNames().includes("message"),enabled);
  for (const name of session.getActiveToolNames()) {
    const {label} = session.getToolDefinition(name);
    assert.equal(label, label.toLowerCase(), name);
  }
  session.dispose();
  assert.deepEqual(errors,[]);
  const branch=manager.getBranch(), last=branch.findLast(e=>e.message?.role==="assistant").message;
  assert.equal(last.stopReason,"stop",last.errorMessage);
  assert.deepEqual(script,[]);
  assert.doesNotMatch(readFileSync(manager.getSessionFile(),"utf8"),/_CANARY/);
  return {views,results};
}
if(phase==="intake") {
  await sdk(B,[],true,"user",true);
  assert.fail("expected interrupted intake");
}
const list={action:"list"}, read={action:"read",ref};
assert.deepEqual((await sdk(B,[])).views,[]);
const outsider = await sdk(C,[list,read,{...question,sender:a}]);
assert.deepEqual(outsider.views,[{items:[]},[]]);
assert.ok(outsider.results.at(-1)[1]); assert.equal(rows().length,1);
const {views:[page,[note],hidden],results}=await sdk(B,[list,read,{...read,ref:legacy},{action:"info",to:a,key:"private",body:"PRIVATE_CANARY"},dispatch]);
assert.equal(page.items.length,1); assert.equal(page.items[0].ref,ref);
assert.equal(page.items[0].offered,true); assert.equal(page.items[0].received,false);
assert.ok(!("body" in page.items[0])); assert.equal(note.body,question.body); assert.deepEqual(hidden,[]);
assert.ok(!rows()[0].receivedCall && !rows()[0].reply);
assert.equal(rows()[1].body,"PRIVATE_CANARY");
const [request]=readdirSync(base+"/requests");
const snapshot=new Handoff(request).read("snapshot");
assert.doesNotMatch(json(snapshot),/_CANARY|"(?:name|toolName)":"message"|Private view requested|"key":"private"/);
assert.equal(snapshot.refs.owner,currentOwner(sessions.get(B).getBranch()).id);
const owners = snapshot.history.filter(m=>m.role==="user");
assert.equal(owners.length,3);
assert.ok(owners.every(m=>json(m).includes("Actual owner")));
assert.equal(results.findLast(r=>r[0]==="execute")[1],true);
console.log("After recipient crash: no replay, explicit read, bare legacy rows hidden, real signed snapshot excludes peer data and preserves owner.");
const ack={action:"ack",ref}, reply={action:"reply",ref,body:"REPLY_CANARY"};
const other=await sdk(A,[work,work]);
assert.deepEqual(other.views.flat().map(m=>m.body),["PRIVATE_CANARY"]);
await assert.rejects(as(A).call({...reply,ref:rows()[1].id})); // info cannot take an answer
const replacement={action:"reissue",ref};
const sender=as(A), next=(await sender.call(replacement)).split(" ")[1].slice(0,-1);
assert.equal(await sender.call(replacement),`Already sent ${next}.`);
await assert.rejects(as(B).call(reply)); await assert.rejects(as(B).call(ack));
const offered=await sdk(B,[work,work,{...ack,ref:next},{...reply,ref:next},{...reply,ref:next}]);
assert.equal(offered.views.length,1); assert.equal(offered.views[0][0].replaces,ref);
assert.match(offered.views[0][0].caution,/do not repeat/);
assert.ok(rows()[2].receivedCall && rows()[2].reply===reply.body);
assert.ok(offered.results.every(r=>!r[1]));
await assert.rejects(as(B).call({...reply,ref:next,body:"altered"}));
await assert.rejects(as(A).call({...replacement,ref:next}));
const {views:[pointer,summary,[old],[answer]]}=await sdk(A,[work,work,list,read,{...read,ref:next}]);
assert.deepEqual(pointer,[{ref:next,from:b,kind:"answer"}]);
assert.equal(summary.items.length,2); assert.equal(summary.items[1].ref,next);
assert.equal(summary.items[1].received,true); assert.equal(summary.items[1].unanswered,false);
assert.equal(old.reissuedAs,next); assert.equal(answer.reply,reply.body);
assert.ok(!answer.body); assert.ok(!old.body);
assert.deepEqual((await sdk(C,[{...read,ref:next}])).views,[[]]);
const again = as(A);
for(let i=0;i<10;i++) await again.call({...question,key:"bulk"+i,body:"bulk"+i});
save({...record,inbox:{environmentId,threadId:randomUUID()}});
assert.deepEqual((await sdk(B,[work],false)).views,[]); save();
const former=sessions.get(B);
sessions.set(B,manager()); bind(B);
await assert.rejects(as(B).call(read,context(former)));
const batches=await sdk(B,[work,work,work,work,work,list]);
assert.deepEqual(batches.views.slice(0,4).map(x=>x.length),[3,3,3,1]);
assert.equal(new Set(batches.views.slice(0,4).flat().map(m=>m.ref)).size,10);
const last=batches.views.at(-1);
assert.equal(last.items.length,8);
const older=(await sdk(B,[{...list,before:last.before}])).views[0];
assert.equal(older.items.length,4);
const second=last.items[0].ref;
await as(B).call({...ack,ref:second}); await assert.rejects(as(A).call({...replacement,ref:second}));
assert.deepEqual((await sdk(B,[work])).views,[]);
assert.equal(rows().length,13);
// Already committed mail survives loss of the sending registration.
await as(A).call({...question,key:"direct"});
const direct=rows().at(-1).id;
host.prepare(`DELETE FROM ${threads}threads WHERE thread_id=?`).run(A.threadId);
save({...record,seats:{[C.threadId]:[{}]}});
assert.deepEqual((await sdk(B,[],true,"agent")).views,[]);
assert.equal(rows().at(-1).boundary,null);
const incoming=await sdk(B,[]);
assert.equal(incoming.views.length,1); assert.equal(incoming.views[0][0].body,question.body);
assert.ok(!rows().at(-1).receivedCall);
assert.deepEqual((await sdk(B,[])).views,[]);
save(); bind(A);
await as(B).call({...reply,ref:direct});
const returned=await sdk(A,[]);
assert.deepEqual(returned.views,[[{ref:direct,from:b,kind:"answer"}]]);
assert.ok(!rows().at(-1).receivedCall && rows().at(-1).replyBoundary);
console.log("SDK: tool-free first offer, no replay, bounded mid-turn delivery, ack, reissue, answer, and new-journal unread verified.");

const peers={action:"peers"};
save({environmentId,inbox:record.inbox});
assert.deepEqual((await sdk(B,[peers])).views,[{me:b,peers:[]}]); save();
for(const p of entries) {
  const {views:[directory]}=await sdk(p,[peers],true,"user",true);
  assert.equal(directory.me,p.address);
  assert.deepEqual(directory.peers.map(x=>[x.name,x.address]).sort(),entries.filter(x=>x!==p).map(x=>[x.name,x.address]).sort());
}
const cross={action:"request",to:c,key:"cross",body:"CROSS_CANARY"};
const sent=await sdk(A,[cross,cross]);
const delivered=rows().at(-1);
assert.deepEqual(sent.results.map(r=>r[2]),[`Sent ${delivered.id}.`,`Already sent ${delivered.id}.`]);
assert.equal(delivered.sender,a); assert.equal(delivered.target,c);
const original=sessions.get(C), start=original.getBranch().length;
// Keep the provider and already loaded actor intact. A lost exclusive
// override must neither consume incoming mail nor leak a destination.
const live=as(C), owner="Pending mail", message={role:"user",content:owner};
const payload={model:id,prompt_cache_key:original.getSessionId(),store:false,
  input:[{role:"user",content:[{type:"input_text",text:owner}]}]};
for(const kind of ["removed","moved","shared"]) {
  const cfg=structuredClone(settings), overrides=cfg.projectSettingsOverrides;
  if(kind!=="removed") overrides.foreign=overrides[C.projectId];
  if(kind!=="shared") delete overrides[C.projectId];
  live.hooks.message_end({message},ctx(C));
  configure(cfg);
  assert.equal(live.hooks.before_provider_request({payload},ctx(C)),undefined);
  assert.equal(rows().at(-1).boundary,null);
  assert.equal(live.start(),false);
  await assert.rejects(live.call(peers)); await assert.rejects(live.call({...question,key:"blocked"}));
  select(B); assert.deepEqual(B.adapter.bindMail(ctx(B)).peers,[{name:A.name,address:a}]);
  const other=as(A); await assert.rejects(other.call({...cross,key:"blocked"}));
  assert.deepEqual(A.adapter.bindMail(ctx(A)).peers,[{name:B.name,address:b}]);
  assert.equal(rows().at(-1).id,delivered.id);
  configure();select(C);assert.ok(live.start());
}
const received=await sdk(C,[null,peers],true,"user",true);
assert.deepEqual(received.results.map(([name,error])=>[name,error]),[["message",false]]);
assert.equal(received.views.length,2); assert.equal(received.views[1].me,c);
assert.equal(received.views[0][0].body,cross.body); assert.equal(received.views[0][0].from,a);
const added=original.getBranch().slice(start).filter(e=>e.message?.role==="user");
assert.equal(added.length,2); assert.equal(currentOwner(original.getBranch()).id,added[1].id);
console.log("Delayed journal: tool-free intake and peers in one SDK session. Removed, moved or shared override denied intake, sending and discovery; other seats unaffected.");
assert.deepEqual((await sdk(C,[])).views,[]);
await sdk(C,[{action:"reply",ref:delivered.id,body:"BACK_CANARY"}]);
assert.equal((await sdk(A,[{action:"read",ref:delivered.id}])).views.at(-1)[0].reply,"BACK_CANARY");
await sdk(C,[{action:"info",to:b,key:"before-dispatch",body:"BOUNDARY_CANARY"}]);
sessions.get(B).appendMessage({role:"user",content:"Earlier dialogue. ".repeat(550),timestamp:1});
const auto=await sdk(B,[dispatch]);
assert.equal(auto.views[0][0].body,"BOUNDARY_CANARY");
const [otherRequest]=readdirSync(base+"/requests").filter(id=>id!==request);
const automatic=new Handoff(otherRequest).read("snapshot");
assert.ok(automatic.fork?.opening,"private offer after the eligible shared owner input");
assert.equal(automatic.fork.seat,b);
assert.equal(automatic.fork.tools.filter(t=>t.name==="message").length,1);
assert.doesNotMatch(json(automatic),/_CANARY|Private Pi agent mail/);
assert.doesNotMatch(json({...automatic,fork:undefined}),/"(?:name|toolName)":"message"|pi1:/);
assert.equal(automatic.refs.owner,currentOwner(sessions.get(B).getBranch()).id);
// An unregistered primary with the same full-access Workflows project and
// provider is not the inbox. A worker must not even register the tool.
const stranger={...B,threadId:randomUUID()}; sessions.set(stranger,manager()); bind(stranger);
select(B); env.T3CODE_THREAD_ID=stranger.threadId; assert.throws(()=>workflows.bindMail(ctx(stranger)));
assert.deepEqual((await sdk(stranger,[],false)).views,[]);
const current=sessions.get(B);
for(const change of [{forkedFrom:{}},{settledAt:"past"},{lineage:{parentThreadId:"another"}}]) {
  bind(B,current,change); assert.deepEqual((await sdk(B,[],false)).views,[]);
}
bind(B,manager()); assert.deepEqual((await sdk(B,[],false)).views,[]);
const fork=manager(B,{parentSession:current.getSessionFile()});
sessions.set(B,fork); bind(B); assert.deepEqual((await sdk(B,[],false)).views,[]);
sessions.set(B,current); bind(B);
select(B); env.QQ_PI_REQUEST=request;
const workerTools=[];
await workflows.default({on(){},registerTool:t=>workerTools.push(t.name)});
assert.ok(!workerTools.includes("message"));
console.log("Private registry: Workflows ↔ alpha ↔ beta, peers lookup, dedupe, owner preserved, worker and unrelated primary excluded.");
