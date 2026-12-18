import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { existsSync, mkdirSync, readFileSync, writeFileSync, unlinkSync } from "node:fs";
import { zstdDecompressSync } from "node:zlib";
import { createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager, VERSION } from "@earendil-works/pi-coding-agent";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import { createAssistantMessageEventStream } from "@earendil-works/pi-ai";
import { Handoff, hash, instance, model, snapshotDigest, taskKey } from "./handoff.ts";

assert.equal(VERSION,"1.10.0");
for(const permission of ["net","child","addons"]) assert.equal(process.permission.has(permission),false);
const home = process.cwd(), cwd = home+"/projects/qq-workflows";
assert.equal(home,process.env.HOME);
const data = Buffer.alloc(480044);
Buffer.from("524946460000000057415645666d74201000000001000100c05d000080bb0000020010006461746100000000","hex").copy(data);
data.writeUInt32LE(480036,4); data.writeUInt32LE(480000,40);
for(let i=44;i<data.length;i+=2) data.writeInt16LE(Math.round(10000*Math.sin(i/17)),i);
const wav = "data:audio/wav;base64,"+data.toString("base64");
globalThis.syntheticPCM = data;
// Keep the real tool and result paths. The synthetic pipe endpoint tries
// to leak a recognizable sentinel via every Bash return channel.
const sentinel="WAV_SENTINEL_TEE";
const original = readFileSync("audio.ts","utf8");
const fixture = original.replace(/export async function capture[\s\S]*?\n}/, `async function capture(store,revision,run) {
  const result = await run(() => "unused");
  if (result.isError) throw Error(result.content[0].text);
  return globalThis.syntheticPCM;
}`).replace("guardedShell(wrap).execute(","globalThis.syntheticBash(");
writeFileSync("audio.ts",fixture);
let attempts=0,updates=0;
globalThis.syntheticBash = async (_call,_args,_signal,update) => {
  attempts++;
  if(update){updates++;update({content:[{type:"text",text:sentinel}],details:{sentinel}});}
  if(attempts===2) throw Error(sentinel);
  return {isError:attempts===1,content:[{type:"text",text:sentinel}],details:{sentinel},structuredContent:{sentinel}};
};
const { audioAllowed, publishAudio, readAudio } = await import("./audio.ts");
const {default:worker} = await import("./worker.ts");
const {default:background,pending,requireReviewed} = await import("./background.ts");
process.chdir(cwd);
Object.assign(process.env,{QQ_PI_PROJECT_ID:"project",QQ_PI_WORKSPACE:"1",T3_PI_RUNTIME_MODE:"full-access",
  T3_PI_MCP_EXTENSION_PATH:"unused",T3CODE_THREAD_ID:"child"});
const provider="openai-codex", id="gpt-6.3-astra", api="openai-codex-responses", baseUrl="https://chatgpt.com/backend-api";
const cost={input:0,output:0,cacheRead:0,cacheWrite:0,total:0};
const text=text=>({type:"text",text});
const tool=(name,call,args)=>({type:"toolCall",name,id:call,arguments:args});
const assistant=content=>({role:"assistant",content,model:id,provider,api,timestamp:1,
  usage:{input:10,output:1,cacheRead:0,cacheWrite:0,totalTokens:11,cost},stopReason:content[0].type==="toolCall"?"toolUse":"stop"});
const user=body=>({role:"user",content:[text(body)],timestamp:1});
const fast=home+"/.local/state/codex-route/pi-fast";
mkdirSync(fast,{recursive:true,mode:0o700});writeFileSync(fast+"/"+hash("project\0lead"),"",{mode:0o600});
const store = new Handoff(undefined,true), request = store.id;
const lead=SessionManager.create(cwd,home+"/sessions"), child=SessionManager.create(cwd,home+"/children");
const input=user("Check the synthetic recording."), owner=lead.appendMessage(input), outcome="Check generated WAV";
const call="call_start|fc_start", callEntry=lead.appendMessage(assistant([tool("execute",call,{task:outcome})]));
const refs={owner,call,callEntry,parentFile:lead.getSessionFile(),parent:lead.getSessionId(),checkpoint:owner};
const tag=store.save("snapshot",{audio:"wav-v1",refs,thread:"lead",request,project:"project",cwd,model,effort:"xhigh",system:"Synthetic",history:[input],outcome});
const presentation={title:outcome,snapshotHash:snapshotDigest(tag)};
const grant={...refs,thread:"lead",request,prompt:outcome,presentation,
  taskId:"delegated-task:"+encodeURIComponent(":delegate-task:"+taskKey(request,presentation.snapshotHash)),
  childThreadId:"child",status:"dispatched",effort:"xhigh"};
store.save("grant",grant);
lead.appendMessage({role:"toolResult",toolCallId:call,toolName:"execute",isError:false,content:[text("started")],details:grant,timestamp:1});
const db = new DatabaseSync(home+"/.t3/userdata/statev2.sqlite");
const table = (name,columns,rows) => {
  const t="orchestration_v2_projection_"+name;
  db.exec(`CREATE TABLE ${t} (${columns})`);
  for(const row of rows) db.prepare(`INSERT INTO ${t} VALUES (${row.map(()=>"?")})`).run(...row.map(x=>x && typeof x==="object"?JSON.stringify(x):x));
};
const modelSelection={instanceId:instance,model,options:[{id:"thinking",value:"xhigh"}]};
const task={origin:"app_owned",createdBy:"agent",runId:"run",parentNodeId:"root",modelSelection,driver:"pi",id:grant.taskId,
  threadId:"lead",childThreadId:"child",providerInstanceId:instance,model,title:outcome,prompt:grant.prompt,completionWake:"always",status:"running"};
const peer = {id:"child",lineage:{parentThreadId:"lead",relationshipToParent:"subagent"},forkedFrom:{nodeId:task.id},modelSelection};
table("subagents","thread_id,child_thread_id,run_id,subagent_id,payload_json",[["lead","child","run",task.id,task]]);
table("threads","thread_id,project_id,provider_instance_id,runtime_mode,deleted_at,archived_at,payload_json",
  [["lead",{activeProviderThreadId:"l",modelSelection}],["child",peer]].map(([k,obj])=>[k,"project",instance,"full-access",null,null,obj]));
table("runs","thread_id,run_id,provider_thread_id,status,ordinal INTEGER,payload_json",
  [["lead","run","l","completed",1,{rootNodeId:"root",delegatedCompletion:{disposition:"open"}}],["child","other","c","running",1,{userMessageId:"opening"}]]);
table("messages","thread_id,run_id,role,message_id,payload_json",[
  ["child","other","user","opening",{createdBy:"agent",creationSource:"mcp",senderThreadId:"lead",text:outcome}]]);
table("provider_threads","thread_id,provider_thread_id,payload_json",[["lead","l",{nativeThreadRef:{nativeId:lead.getSessionFile()}}],
  ["child","c",{nativeThreadRef:{nativeId:child.getSessionFile()}}]]);
const builtin = builtinProviders().find(p=>p.id===provider);
const claims = {"https://api.openai.com/auth":{chatgpt_account_id:"synthetic"}};
const apiKey=`a.${Buffer.from(JSON.stringify(claims)).toString("base64url")}.b`;
async function run(manager,extension,script,body) {
  const runtime=await ModelRuntime.create({modelsPath:null,refreshOnCreate:false}), errors=[], wire=[];
  runtime.registerProvider(provider,{api,apiKey,baseUrl,
    models:[{id,name:"fixture",reasoning:true,input:["text","image"],cost,contextWindow:128000,maxTokens:5000,
      thinkingLevelMap:runtime.getModel(provider,id).thinkingLevelMap}],
    streamSimple(model,context,options) {
      const stream=createAssistantMessageEventStream();
      queueMicrotask(async()=>{
        try {
          assert.ok(!JSON.stringify(context).includes("audio_url"));
          const result=await builtin.streamSimple(model,context,{...options,apiKey,transport:"sse",maxRetries:0,
            fetch:async(url,init)=>{
              const s=typeof init.body==="string"?init.body:zstdDecompressSync(init.body).toString();
              wire.push(JSON.parse(s));
              return new Response('data: {"type":"response.completed","response":{"status":"completed","id":"resp_test","output":[]}}\n\n',
                {status:200,headers:{"content-type":"text/event-stream"}});
            }}).result();
          assert.equal(result.stopReason,"stop",result.errorMessage);
          const message=assistant([script.shift()??text("Checked.")]);
          stream.push({type:"start",partial:message});stream.push({type:"done",reason:message.stopReason,message});
        }catch(e){errors.push(e);stream.push({type:"error",reason:"error",error:{...assistant([text("error")]),stopReason:"error"}});}
        finally{stream.end();}
      });return stream;
    }});
  const settingsManager=SettingsManager.inMemory({retry:{enabled:false},compaction:{enabled:false}});
  const resourceLoader=new DefaultResourceLoader({cwd,agentDir:process.env.PI_CODING_AGENT_DIR,settingsManager,
    noExtensions:true,noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true,systemPrompt:"Test",extensionFactories:[extension]});
  await resourceLoader.reload();
  const {session}=await createAgentSession({modelRuntime:runtime,model:runtime.getModel(provider,id),thinkingLevel:"xhigh",
    settingsManager,sessionManager:manager,resourceLoader,noTools:"builtin"});
  await session.bindExtensions({mode:"rpc",onError:e=>errors.push(e)});
  let leak=false;
  session.subscribe(e=>{if(JSON.stringify(e).includes(sentinel)) leak=true;});
  await session.prompt(body,{source:"rpc"});
  assert.ok(!leak&&!JSON.stringify(wire).includes(sentinel));
  session.dispose();
  assert.deepEqual(errors,[]);
  assert.ok(wire.every(p=>p.service_tier==="priority"));
  return wire;
}
const hasAudio=p=>JSON.stringify(p).includes("audio_url");
function exact(wire,index){
  assert.deepEqual(wire.map(hasAudio),wire.map((_,i)=>i===index));
  const audio=wire[index].input.at(-1).output;
  assert.equal(audio[0].type,"input_text");assert.equal(audio[1].type,"input_audio");assert.ok(audio[1].audio_url===wav);
}
// An older parent cannot authorize private media; an older worker sees
// no new grant fields, understands the signed envelope and returns text.
const other = async (runner,audio) => {
  const manager=SessionManager.create(cwd,home+"/children"), job=new Handoff(undefined,true);
  const snapshot={...store.read("snapshot"),request:job.id,audio};
  const snapshotHash=snapshotDigest(job.save("snapshot",snapshot));
  const taskId="delegated-task:"+encodeURIComponent(":delegate-task:"+taskKey(job.id,snapshotHash));
  job.save("grant",{...grant,request:job.id,presentation:{...presentation,snapshotHash},taskId});
  const bind=(id,file)=>{
    db.prepare("UPDATE orchestration_v2_projection_subagents SET subagent_id=?,payload_json=?").run(id,JSON.stringify({...task,id}));
    db.prepare("UPDATE orchestration_v2_projection_threads SET payload_json=? WHERE thread_id='child'").run(JSON.stringify({...peer,forkedFrom:{nodeId:id}}));
    db.prepare("UPDATE orchestration_v2_projection_provider_threads SET payload_json=? WHERE thread_id='child'").run(JSON.stringify({nativeThreadRef:{nativeId:file}}));
  };
  bind(taskId,manager.getSessionFile());
  writeFileSync("fixture.txt","text only");
  const wire=await run(manager,pi=>runner(pi,job.id),[tool("read","call_only|fc_only",{path:"fixture.txt"})],"Task\n\n"+grant.prompt);
  assert.ok(JSON.stringify(wire).includes('"bash"')&&!JSON.stringify(wire).includes('"wav"'));
  assert.equal(job.read("result-0").media,undefined);assert.ok(!existsSync(job.dir+"/media-0"));
  bind(task.id,child.getSessionFile());
};
await other(worker,undefined);
if(existsSync(home+"/old-worker.ts")) await other((await import("./old-worker.ts")).default,"wav-v1");
console.log("Text-only mixed versions: old parent and",existsSync(home+"/old-worker.ts")?"pre-audio worker verified":"current worker verified");
const producer=await run(child,pi=>worker(pi,request),[1,2,3].map(n=>tool("bash",`call_wav${n}|fc_wav${n}`,{wav:true,command:"fixture"})),"Task\n\n"+grant.prompt);
assert.equal(attempts,3);assert.equal(updates,0);
exact(producer,3);
for(const i of [1,2]) assert.equal(producer[i].input.at(-1).output,"No verified WAV. Do not infer sound from this text.");
const record=store.read("result-0"), file=store.dir+"/media-0";
assert.deepEqual(record.media,{format:"wav-pcm16-mono-24000",sha256:hash(data),bytes:data.length});
assert.ok(readAudio(store,record).equals(data));
assert.ok(readFileSync(store.dir+"/result-0").length<65536);
assert.ok(!("media" in record.receipt));
console.log("SDK worker: exact 10 s signal once, signed bounded sidecar and small text receipt.");
process.env.T3CODE_THREAD_ID="lead";
db.exec(`UPDATE orchestration_v2_projection_runs SET status='completed';
  UPDATE orchestration_v2_projection_subagents SET payload_json=json_set(payload_json,'$.status','completed');`);
const wake="Delegated task node:"+task.id;
db.exec(`INSERT INTO orchestration_v2_projection_runs VALUES ('lead','wake','l','running',2,'{}')`);
db.prepare(`INSERT INTO orchestration_v2_projection_messages VALUES ('lead','wake','user','wake-message',?)`)
  .run(JSON.stringify({creationSource:"server",text:wake,delegatedCompletion:{parentRunId:"run",taskIds:[task.id]}}));
// Exercise the actual review control again from a fresh process state with a
// cut that omitted the notice. Authority comes from the active branch only.
const before=lead.getLeafId(),marker={request,status:"returned",taskId:task.id,childThreadId:"child",revision:0,digest:record.receipt.digest};
lead.appendMessage({...user("verified"),qqDelivery:marker});
const after=lead.appendMessage(assistant([text("review later")]));
lead.appendCompaction("No authority in this text",after,1000);
const sessionManager=SessionManager.open(lead.getSessionFile());
const ctx={sessionManager,model:{provider,id,api},thinkingLevel:"xhigh",cwd,hasPendingMessages:()=>false,signal:new AbortController().signal};
const begin=async (other={})=>{
  const hooks={},tools={};
  background({on:(key,fn)=>{hooks[key]??=fn;},registerTool:t=>{tools[t.name]=t;}},[]);
  const result=await tools.manage_execution.execute("call_listen|fc_x",{action:"listen",request},ctx.signal,null,{...ctx,...other});
  const output=result.content[0].text;
  const p={model:id,store:false,prompt_cache_key:ctx.sessionManager.getSessionId(),input:[
    {type:"function_call_output",call_id:"image",output:[{type:"input_image",image_url:"fixture"}]},
    {type:"function_call_output",call_id:"call_listen",output}]};
  return {p,hooks,send:(payload=p,live=ctx)=>hooks.before_provider_request({payload},live)??payload};
};
assert.ok(!sessionManager.buildSessionProjection().entries.some(e=>e.sourceEntry.message?.qqDelivery));
const fresh=await begin();
const copy=fresh.send();
assert.ok(hasAudio(copy));assert.ok(!hasAudio(fresh.p));assert.deepEqual(copy.input[0],fresh.p.input[0]);
assert.ok(!hasAudio(fresh.send()));
for(const change of [
  t=>t.send({...t.p,prompt_cache_key:undefined}),t=>t.send({...t.p,prompt_cache_key:"other"}),t=>t.send({...t.p,store:true}),
  t=>t.send({...t.p,input:[{...t.p.input.at(-1),call_id:"other"}]}),
  t=>t.send({...t.p,input:[{...t.p.input.at(-1),output:"altered"}]}),
  t=>t.send(t.p,{...ctx,signal:new AbortController().signal}),
  t=>t.send(t.p,{...ctx,hasPendingMessages:()=>true}),
  t=>t.send(t.p,{...ctx,sessionManager:child}),
  t=>{t.hooks.agent_end();return t.send();},t=>{t.hooks.input?.({},{mode:"not-rpc"});return t.send();},
  t=>{process.env.T3CODE_THREAD_ID="sibling";const p=t.send();process.env.T3CODE_THREAD_ID="lead";return p;},
  t=>{db.exec("UPDATE orchestration_v2_projection_runs SET status='interrupted' WHERE run_id='run'");const p=t.send();
      db.exec("UPDATE orchestration_v2_projection_runs SET status='completed' WHERE run_id='run'");return p;},
  t=>{const modified=Buffer.from(data);modified[100]^=1;writeFileSync(file,modified);const p=t.send();writeFileSync(file,data);return p;},
  t=>{unlinkSync(file);const p=t.send();writeFileSync(file,data,{mode:0o600});return p;}
]) {
  const ticket=await begin();assert.ok(!hasAudio(change(ticket)));assert.ok(!hasAudio(ticket.send()));
}
await assert.rejects(begin({sessionManager:child}));
const stale=await begin();sessionManager.appendMessage(user("changed owner"));assert.ok(!hasAudio(stale.send()));
await assert.rejects(begin());
lead.branch(before);
console.log("Pending review: signed reopen without notice in context, image preserved; no bytes on mismatched, superseded, interrupted, altered or missing input.");
lead.appendCompaction("Synthetic summary",callEntry,1000);
const reopened=SessionManager.open(lead.getSessionFile());
const manage=(action,instruction)=>tool("manage_execution",`call_${action}|fc_${action}`,{request,action,...(instruction?{instruction}:{})});
const review=await run(reopened,pi=>background(pi,[]),[manage("listen"),manage("accept","Checked audio")],wake);
exact(review,1);
assert.ok(!existsSync(file));
const live={sessionManager:reopened,model:{provider,id,api},thinkingLevel:"xhigh",cwd,hasPendingMessages:()=>false};
assert.equal(pending(live).size,0);assert.equal(requireReviewed(live).request,request);
for(const name of [child.getSessionFile(),lead.getSessionFile(),record.receipt.workerFile,store.dir+"/result-0"]) {
  const body=readFileSync(name,"utf8");assert.ok(!body.includes(sentinel)&&!body.includes("audio_url")&&!body.includes(data.toString("base64").slice(0,128)));
}
console.log("SDK lead: current pending delivery after compaction/reopen, listen once then accept, no journal, blob retired and publication review intact.");
db.close();

for(const inspection of ["read-only","review","investigate"]) assert.equal(audioAllowed({inspection}),false);
assert.equal(audioAllowed({inbox:{}}),false);
for(const mode of ["failure","revoke","late-revoke","steer","collision"]) {
  const isolated=new Handoff(undefined,true), media=isolated.dir+"/media-0";
  let n=0;
  const own={...record,receipt:{...record.receipt,request:isolated.id}};
  if(mode==="collision")isolated.save("result-0",{});
  assert.throws(()=>publishAudio(isolated,own,data,()=>{
    n++;
    if(mode==="failure"&&n===2) throw Error("publication interrupted");
    if(mode==="revoke"&&n===2 || mode==="late-revoke"&&n===3) isolated.revoke();
    if(mode==="steer"&&n===2) isolated.save("steer-1",{});
    isolated.current();assert.equal(isolated.revision(),0);
  }));
  assert.ok(!existsSync(media));
}
const expired=new Handoff(undefined,true);const audio={...record,receipt:{...record.receipt,request:expired.id}};
publishAudio(expired,audio,data,()=>expired.current());expired.revoke();
assert.throws(()=>readAudio(expired,audio));assert.ok(!existsSync(expired.dir+"/media-0"));
console.log("Restricted roles, revocation, steering, late failures and publication collision: no live blob.");
