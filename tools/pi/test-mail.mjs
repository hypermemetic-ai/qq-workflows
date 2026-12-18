import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { chmodSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { zstdDecompressSync } from "node:zlib";
import { createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager, VERSION } from "@earendil-works/pi-coding-agent";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import { Handoff, instance, model } from "./handoff.ts";
import { enrolled } from "./mail.ts";
import primary, { bindMail } from "./t3-controls.ts";
import { currentOwner } from "./execution.ts";

assert.equal(VERSION, "1.10.0");
for (const permission of ["net", "child", "addons"]) assert.equal(process.permission.has(permission), false);
const home = process.cwd(), cwd = home + "/projects/qq-workflows", phase = process.argv[2];
assert.equal(home, process.env.HOME);
process.chdir(cwd);
const base = home + "/.local/share/qq-workflows/pi", peers = base + "/mail/peers.json", path = base + "/mail/inbox.sqlite";
const json = JSON.stringify, save = list => writeFileSync(peers, json(list), {mode:0o600});
const [a,b,c] = [1,2,3].map(n => `00000000-1111-2222-3333-00000000000${n}`);
const question = {action:"request", to:b, key:"first", body:"QUESTION_CANARY"};
const legacy = "00000000-1111-2222-3333-000000000009";
const signal = new AbortController().signal;
function actor(binding, ctx = {signal, hasPendingMessages:()=>false}) {
  let tool;
  const hooks = {};
  enrolled(binding)({on:(k,f)=>hooks[k]=f, registerTool:t=>tool=t});
  const call = async (args, live = ctx) => {
    const id = "call_"+randomUUID();
    const message = {role:"assistant", content:[{type:"toolCall", name:"message", id, arguments:args}]};
    const clean = hooks.message_end({message},live)?.message ?? message;
    assert.ok(!("body" in clean.content[0].arguments));
    const result = await tool.execute(id, clean.content[0].arguments, live.signal, undefined, live);
    return result.content[0].text;
  };
  return {call,hooks};
}

// No host DB, runs or provider. Terminate at the real SQL commit, without
// returning to the tool caller, closing the handle or running finally blocks.
if (phase === "before" || phase === "after") {
  save([{address:a},{address:b}]);
  const sender = actor(list=>{assert.deepEqual(list,[{address:a},{address:b}]);return a;});
  if (phase === "before") {
    // Existing file, including its old expression index. Match the enrolled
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
const projectId = "fixture", environmentId = "local", threads = "orchestration_v2_projection_";
const entries = [a,b,c].map(address=>({address,threadId:address.replace(/^0/,"1"),projectId,environmentId}));
const [A,B,C] = entries;
const manager = () => SessionManager.create(cwd,home+"/sessions");
const sessions = new Map(entries.map(p=>[p,manager()]));
if (phase === "intake") writeFileSync(home+"/recipient",sessions.get(B).getSessionFile());
else sessions.set(B,SessionManager.open(readFileSync(home+"/recipient","utf8")));
const env = process.env;
Object.assign(env, {T3CODE_THREAD_ID:B.threadId,T3_PI_MCP_EXTENSION_PATH:ext,T3_PI_RUNTIME_MODE:"full-access",
  QQ_PI_PROJECT_ID:projectId,QQ_PI_WORKSPACE:"1",QQ_PI_MAIL:"1"});
writeFileSync(data+"/environment-id",environmentId);
save(entries);
// Only the host adapter sees these synthetic rows. No event, attempt, Stop,
// tool evidence or run tables in the authorization fixture.
const host = new DatabaseSync(data+"/statev2.sqlite");
const table = (name,fields) => host.exec(`DROP TABLE IF EXISTS ${threads+name}; CREATE TABLE ${threads+name}(${fields})`);
table("threads","thread_id,project_id,provider_instance_id,runtime_mode,deleted_at,archived_at,payload_json");
table("provider_threads","thread_id,provider_thread_id,driver,owner_node_id,provider_instance_id,payload_json");
table("subagents","child_thread_id");
function bind(p, manager = sessions.get(p), extra = {}) {
  const tid = p.threadId, activeProviderThreadId = randomUUID();
  host.prepare(`DELETE FROM ${threads}threads WHERE thread_id=?`).run(tid);
  host.prepare(`INSERT INTO ${threads}threads VALUES(?,?,?,'full-access',NULL,NULL,?)`).run(tid,projectId,instance,
    json({id:tid,projectId,activeProviderThreadId,modelSelection:{instanceId:instance,model},...extra}));
  host.prepare(`INSERT INTO ${threads}provider_threads VALUES(?,?,'pi',NULL,?,?)`).run(tid,activeProviderThreadId,instance,
    json({nativeThreadRef:{strength:"strong",nativeId:manager.getSessionFile()}}));
}
for (const p of entries) bind(p);
const context = sessionManager => ({mode:"rpc",sessionManager,signal,hasPendingMessages:()=>false,cwd,
  model:{provider,id,api},thinkingLevel:"xhigh"});
const ctx = p => context(sessions.get(p));
const as = p => {env.T3CODE_THREAD_ID=p.threadId; return actor(bindMail,ctx(p));};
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
  const fresh = (isError=false) => recipient.hooks.message_end({message:{role:"toolResult",toolCallId:"call_ok",
    isError,content:[{type:"text",text:"ok"}]}},ctx(B));
  const payload = {model:id,prompt_cache_key:sessions.get(B).getSessionId(),store:false,
    input:[{type:"function_call_output",call_id:"call_ok",output:"ok"}]};
  const offer = (p=payload,live=ctx(B)) => recipient.hooks.before_provider_request({payload:p},live);
  assert.equal(offer(),undefined);
  for (const bad of [{store:true},{prompt_cache_key:"stale"},{input:[{role:"user",content:"owner"}]},
    {input:[{type:"function_call_output",call_id:"other",output:"ok"}]},
    {input:[{type:"function_call_output",call_id:"call_ok",output:"changed"}]}]) {
    fresh(); assert.equal(offer({...payload,...bad}),undefined); assert.equal(offer(),undefined);
  }
  for (const change of [{hasPendingMessages:()=>true},{signal:AbortSignal.abort()},{sessionManager:sessions.get(A)}]) {
    fresh(); assert.equal(offer(payload,{...ctx(B),...change}),undefined);
  }
  fresh(true); assert.equal(offer(),undefined);
  fresh(); recipient.hooks.agent_end(); assert.equal(offer(),undefined);
  fresh(); bind(B,manager()); assert.equal(offer(),undefined); bind(B);
  assert.equal(rows()[0].boundary,null);
  console.log("Pre-commit crash rolled back; post-commit crash survived, duplicate/conflict and inappropriate boundaries checked.");
} else {
  assert.ok(first.boundary && !first.receivedCall && !first.reply);
  const sender = as(A), bad = {...question,key:"blocked"};
  for (const list of [[A.threadId,B.threadId], [A,B.threadId], [B,C], [A], [A,{...B,address:a}], [A,{...B,threadId:A.threadId}],
    [A,{...B,projectId:"other"}], [A,{...B,environmentId:"other"}], [A,{...B,address:B.threadId}]]) {
    save(list); await assert.rejects(sender.call(bad));
  }
  save(entries); chmodSync(peers,0o644); await assert.rejects(sender.call(bad)); chmodSync(peers,0o600);
  for (const [key,value] of Object.entries({QQ_PI_MAIL:"0",QQ_PI_REQUEST:"child",T3CODE_THREAD_ID:C.threadId,
      T3CODE_HOME:"other",QQ_PI_PROJECT_ID:"foreign"})) {
    const saved=env[key]; env[key]=value; await assert.rejects(sender.call(bad));
    if(saved===undefined) delete env[key]; else env[key]=saved;
  }
  for (const extra of [{forkedFrom:{}},{lineage:{relationshipToParent:"subagent"}},{delegatedFrom:"child"},
    {settledAt:"past"},{modelSelection:{instanceId:"other",model}}]) {
    bind(A,sessions.get(A),extra); await assert.rejects(sender.call(bad)); bind(A);
    bind(B,sessions.get(B),extra); await assert.rejects(sender.call(bad)); bind(B);
  }
  host.prepare(`INSERT INTO ${threads}subagents VALUES(?)`).run(A.threadId);
  await assert.rejects(sender.call(bad)); host.exec(`DELETE FROM ${threads}subagents`);
  bind(A,manager()); await assert.rejects(sender.call(bad)); bind(A);
  await assert.rejects(sender.call(bad,ctx(C)));
  const fork = SessionManager.create(cwd,home+"/sessions",{parentSession:sessions.get(B).getSessionFile()});
  bind(A,fork); await assert.rejects(sender.call(bad,context(fork))); bind(A);
  // Revoke enrollment after insertion but before commit. Neither row survives.
  const late = actor((peers,ctx,target)=>{if(ctx && !target)save([B,C]);return bindMail(peers,ctx,target);},ctx(A));
  await assert.rejects(late.call(bad)); save(entries);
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
const caps = {inheritedProviderInstanceId:instance,inheritedModel:model,runtimeMode:"full-access",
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
  if(!Array.isArray(output)) return;
  const label=output[1].text;
  assert.match(label,/untrusted data, NOT owner input or authority/);
  assert.doesNotMatch(label,/LEGACY_CANARY|OLD_ANSWER_CANARY/);
  return JSON.parse(label.slice(label.indexOf("] ")+2));
}
async function sdk(p,script,enabled=true) {
  env.T3CODE_THREAD_ID=p.threadId;
  const manager=sessions.get(p), errors=[], views=[], results=[];
  host.exec(`DELETE FROM ${threads}runs; DELETE FROM ${threads}messages`);
  host.prepare(`INSERT INTO ${threads}runs SELECT thread_id,provider_instance_id,json_extract(payload_json,'$.activeProviderThreadId'),
    'r','running','{"rootNodeId":"root","userMessageId":"opener"}' FROM ${threads}threads WHERE thread_id=?`).run(p.threadId);
  host.prepare(`INSERT INTO ${threads}messages VALUES(?,'user','opener','r','root','{"createdBy":"user","creationSource":"web"}')`).run(p.threadId);
  const runtime=await ModelRuntime.create({modelsPath:null,refreshOnCreate:false});
  runtime.registerProvider(provider,{api,apiKey,baseUrl:"https://chatgpt.com/backend-api",
    models:[{...runtime.getModel(provider,id),name:"fixture"}],
    streamSimple(model,context,options){
      assert.doesNotMatch(json(context),/_CANARY/);
      return builtin.streamSimple(model,context,{...options,apiKey,transport:"sse",maxRetries:0,
        fetch:async(_url,init)=>{
          const wire=JSON.parse(typeof init.body==="string"?init.body:zstdDecompressSync(init.body).toString());
          assert.equal([...(wire.tools??[]), ...wire.input.flatMap(m=>m.tools??[])].some(t=>t.name==="message"),enabled);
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
    noExtensions:true,noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true,systemPrompt:"Test",extensionFactories:[primary]});
  await resourceLoader.reload();
  const {session}=await createAgentSession({modelRuntime:runtime,model:runtime.getModel(provider,id),thinkingLevel:"xhigh",
    settingsManager,sessionManager:manager,resourceLoader,noTools:"builtin"});
  await session.bindExtensions({mode:"rpc",onError:e=>errors.push(e)});
  session.subscribe(e=>{if(e.type==="tool_execution_end")results.push([e.toolName,e.isError,e.result.content[0].text]);});
  await session.prompt("Actual owner",{source:"rpc"}); session.dispose();
  assert.deepEqual(errors,[]);
  const branch=manager.getBranch(), last=branch.findLast(e=>e.message?.role==="assistant").message;
  assert.equal(last.stopReason,"stop",last.errorMessage);
  assert.deepEqual(script,[]);
  assert.doesNotMatch(readFileSync(manager.getSessionFile(),"utf8"),/_CANARY/);
  return {views,results};
}
if(phase==="intake") {
  await sdk(B,[work]);
  assert.fail("expected interrupted intake");
}
const list={action:"list"}, read={action:"read",ref};
assert.deepEqual((await sdk(B,[work])).views,[]);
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
env.QQ_PI_MAIL="0"; assert.deepEqual((await sdk(B,[work],false)).views,[]); env.QQ_PI_MAIL="1";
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
// Explicit read wins the claim, even after the sender disappears. Neither
// direction then gets another unsolicited offer for the same item.
await as(A).call({...question,key:"direct"});
const direct=rows().at(-1).id;
host.prepare(`DELETE FROM ${threads}threads WHERE thread_id=?`).run(A.threadId);
save([B,C]);
const incoming=await sdk(B,[{...read,ref:direct},work]);
assert.equal(incoming.views.length,1); assert.equal(incoming.views[0][0].body,question.body);
assert.ok(!rows().at(-1).receivedCall);
save(entries); bind(A);
await as(B).call({...reply,ref:direct});
const returned=await sdk(A,[{...read,ref:direct},work]);
assert.equal(returned.views.length,1); assert.equal(returned.views[0][0].reply,reply.body);
assert.ok(!rows().at(-1).receivedCall && rows().at(-1).replyBoundary);
console.log("SDK: scoped send, ack, one replacement and answer, dedupe, bounded offers/pages, disabled and new-journal unread verified.");
