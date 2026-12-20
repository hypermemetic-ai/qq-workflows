// Real Pi tools, hooks, grants, serializer, SSE adapter and HTTP headers.
// Script T3, the credential socket and the Responses endpoint, never launch.
import assert from 'node:assert/strict';
import childProcess,{execFileSync} from 'node:child_process';
import {syncBuiltinESMExports} from 'node:module';
import {PassThrough} from 'node:stream';
import {EventEmitter} from 'node:events';
import {createHash,randomUUID} from 'node:crypto';
import {chmodSync,existsSync,mkdirSync,readFileSync,unlinkSync,writeFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {zstdDecompressSync} from 'node:zlib';
import {createAgentSession,DefaultResourceLoader,ModelRuntime,SessionManager,SettingsManager} from '@earendil-works/pi-coding-agent';
import primary from './t3-controls.ts';
import {Handoff,hash,instance,model,projection} from './handoff.ts';
const programme=process.argv[2]==='programme';
for (const p of ['net','child','addons']) assert.equal(process.permission.has(p),p==='child'&&programme);
const env=process.env,home=env.HOME,root=home+'/projects/qq-workflows',host=home+'/.t3',json=JSON.stringify;
assert.equal(home,process.cwd()); assert.equal(env.TMPDIR,home);
const project='f222c9ae-9138-4e9e-aed8-ac655b6ee144',actor=randomUUID(),ext=host+'/caches/pi-t3-mcp-extension.ts';
let lead=SessionManager.create(root,home+'/sessions');
const selection={instanceId:instance,model,options:[{id:'thinking',value:'xhigh'}]};
const speed=home+'/.local/state/codex-route/pi-fast';
for(const dir of ['userdata','caches','workflow-support'])mkdirSync(host+'/'+dir,{recursive:true});
mkdirSync(speed,{recursive:true,mode:0o700});
const fast=speed+'/'+createHash('sha256').update(project+'\0'+actor).digest('hex');
writeFileSync(fast,'',{mode:0o600});
process.chdir(root);
Object.assign(env,{QQ_PI_PROJECT_ID:project,QQ_PI_WORKSPACE:'1',T3CODE_THREAD_ID:actor,T3_PI_MCP_EXTENSION_PATH:ext,T3_PI_RUNTIME_MODE:'full-access'});
writeFileSync('example.txt','real read result');
const native='<!-- QQ_NATIVE_T3_START -->\nNATIVE-ONLY\n<!-- QQ_NATIVE_T3_END -->';
writeFileSync(home+'/global.md','OWNER-RULE\n# The architect\n'+native+'\nMACHINE-RULE');
writeFileSync('AGENTS.md','CHECKOUT-RULE\n'+native);
const policy = ['CONTROLS','PROFILE'].map(name=>readFileSync(home+'/../'+name+'.md','utf8').trim()).join('\n\n');
function rules(packet,worker=false){
  const prompt=packet.input.filter(m=>m.role==='developer').map(m=>m.content).join('\n');
  assert.doesNotMatch(prompt,/NATIVE-ONLY|QQ_NATIVE_T3|STALE-POLICY|# Pi lead|## Workflows on Pi|## Project controls/);
  for(const rule of ['OWNER-RULE','# The architect','MACHINE-RULE','CHECKOUT-RULE'])assert.equal(prompt.split(rule).length,2,rule);
  for(const rule of ['# Pi controls','## Workflows controls'])assert.equal(prompt.split(rule).length,worker?1:2,rule);
  return prompt;
}
writeFileSync(host+'/userdata/environment-id','fixture');
const register=threadId=>writeFileSync(host+'/workflow-support/registry.json',json({environmentId:'fixture',seats:{[threadId]:[]},inbox:{threadId,environmentId:'fixture'}}),{mode:0o600});
register(actor);
const support=host+'/workflow-support/instructions.json';
const instructions={
  version:1,projects:{[project]:{domain:'General',threads:{[actor]:'Visuals'}}},
  documents:{lead:'SYNTH-LEAD',plan:'SYNTH-PLAN',research:'SYNTH-RESEARCH',animation:'SYNTH-ANIM',
    effects:'SYNTH-EFFECTS',review:'SYNTH-REVIEW',other:'SYNTH-OTHER',host:'BRIDGE'},
  rules:[
    {project,domain:'Visuals',role:'architect',phase:'delivery',documents:['lead','host','lead']},
    {role:'architect',phase:'planning',documents:['plan']},
    {role:'research',documents:['research']},
    {domain:'Visuals',role:'implementation',workType:'animation',documents:['animation']},
    {domain:'Visuals',role:'implementation',workType:'effects',documents:['effects']},
    {domain:'Visuals',role:'review',workType:'effects',documents:['review','host']},
    {domain:'General',documents:['other']},
  ]
};
function routed(packet,...expected){
  const prompt=packet.input.filter(m=>m.role==='developer').map(m=>m.content).join('\n');
  assert.deepEqual(prompt.match(/SYNTH-[A-Z]+/g)??[],expected);
  assert.equal(prompt.split('BRIDGE').length,2);
}
const db=new DatabaseSync(host+'/userdata/statev2.sqlite'),table='orchestration_v2_projection_';
db.exec('CREATE TABLE projection_projects(project_id,workspace_root,deleted_at,archived_at)');
db.prepare('INSERT INTO projection_projects VALUES(?,?,NULL,NULL)').run(project,root);
for(const [name,columns] of Object.entries({
  threads:'thread_id,project_id,provider_instance_id,runtime_mode,deleted_at,archived_at,active_provider_thread_id',
  runs:'thread_id,run_id,provider_thread_id,status,ordinal INTEGER,provider_instance_id',
  provider_threads:'thread_id,provider_thread_id,provider_instance_id,driver,owner_node_id',
  messages:'thread_id,run_id,role,message_id,node_id', subagents:'thread_id,child_thread_id,run_id,subagent_id',
}))db.exec(`CREATE TABLE ${table+name}(${columns},payload_json)`);
function add(name,...args){db.prepare(`INSERT INTO ${table+name} VALUES(${args.map(()=>'?')})`).run(...args.map(a=>a&&typeof a==='object'?json(a):a));}
function bind(id,manager,extra={}){
  add('threads',id,project,instance,'full-access',null,null,id,{id,projectId:project,activeProviderThreadId:id,modelSelection:selection,...extra});
  add('provider_threads',id,id,instance,'pi',null,{nativeThreadRef:{driver:'pi',strength:'strong',nativeId:manager.getSessionFile()}});
}
bind(actor,lead);
const jobs=[],bridge='mcp__t3-code__',calls=[];
writeFileSync(ext,`export default function(pi){
  // T3 may shallow-copy the top-level request when projecting a tier.
  pi.on('before_provider_request',({payload})=>{
    if(globalThis.drift)payload.input[1].content+=' Late drift.';
    return {...payload};
  });
  pi.on('before_agent_start',e=>{
    if(e.systemPromptOptions.forceSystemPrompt!==undefined)return {systemPrompt:e.systemPrompt+' BRIDGE'};
    e.systemPromptOptions.sections.t3_code_orchestration='BRIDGE';
  });
  for(const name of ['orchestrator_capabilities','delegate_task','pull_request_read','pull_request_create','pull_request_merge'])pi.registerTool({
    name:'${bridge}'+name,label:name,description:'HOST_ONLY '+name,parameters:{type:'object',properties:{}},
    async execute(call,args,signal,_update,ctx){
      if(name==='pull_request_read') {
        const denied=await ctx.executeTool('${bridge}delegate_task',{task:'nested'},{signal});
        if(!denied.isError)throw Error('Unscoped nested tool was allowed');
      }
      return {content:[{type:'text',text:JSON.stringify(globalThis.hostCall(name,args))}],details:{server:'t3-code',tool:name}};}
  });
}`);
let run;
globalThis.hostCall=(name,args)=>{
  calls.push(name);
  if(name.startsWith('pull_request_')&&globalThis.forge)return globalThis.forge(name,args);
  if(name==='pull_request_read')return 'PRIVATE_current';
  if(name==='orchestrator_capabilities')return {...(existsSync(support)?{workTypes:['animation','effects']}:{}),parentThreadId:actor,inheritedProviderInstanceId:instance,inheritedModel:model,
    runtimeMode:'full-access',features:{cancellation:true,appOwnedSubagents:true},providers:[{providerInstanceId:instance,
    driverKind:'pi',canRunChildTask:true,models:[{id:model,options:[{id:'thinking',values:['xhigh']}]}]}]};
  assert.equal(name,'delegate_task');
  const id=randomUUID(),taskId='delegated-task:'+encodeURIComponent(':delegate-task:'+args.clientRequestId);
  const manager=SessionManager.create(root,home+'/children');
  const assignment=args.role?{role:args.role,workType:args.workType}:undefined;
  const prompt=args.role&&args.role!=='general'?'Act as the '+args.role+' sub-agent for this task.\n\n'+args.task:args.task;
  bind(id,manager,{lineage:{assignment,parentThreadId:actor,relationshipToParent:'subagent'},forkedFrom:{nodeId:taskId}});
  add('runs',id,id,id,'running',1,instance,{userMessageId:id});
  add('messages',id,id,'user',id,id,{createdBy:'agent',creationSource:'mcp',senderThreadId:actor,text:prompt});
  add('subagents',actor,id,run,taskId,{id:taskId,origin:'app_owned',createdBy:'agent',parentNodeId:run,runId:run,
    modelSelection:selection,driver:'pi',threadId:actor,childThreadId:id,providerInstanceId:instance,model,
    title:args.title,prompt,assignment,completionWake:'always',status:'running'});
  jobs.push({id,manager,store:new Handoff(args.clientRequestId.slice(8,44))});
  return {model,providerInstanceId:instance,options:selection.options,taskId,childNodeId:taskId,childThreadId:id};
};
const [provider,id]=model.split('/');
const runtime=await ModelRuntime.create({modelsPath:null,refreshOnCreate:false});
const apiKey=`a.${Buffer.from(json({'https://api.openai.com/auth':{chatgpt_account_id:'synthetic'}})).toString('base64url')}.b`;
// Load the router separately as in Pi. Mock only its private credential socket.
const probe=home+'/probe.ts';
writeFileSync(probe,readFileSync(home+'/codex-route.ts','utf8')
  .replace(/function lookup\([\s\S]*?\n}/,'const lookup = globalThis.fixtureLookup;'));
globalThis.fixtureLookup=async (_mode,_signal,old)=>({token:old?apiKey+'2':apiKey,account:'synthetic'});
const loader=new DefaultResourceLoader({cwd:root,agentDir:env.PI_CODING_AGENT_DIR,noExtensions:true,
  noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true,additionalExtensionPaths:[probe]});
await loader.reload();
assert.deepEqual(loader.getExtensions().errors,[]);
const adapter=loader.getExtensions().runtime.pendingNativeProviderRegistrations.find(r=>r.provider.id===provider).provider;
const text=t=>({type:'message',role:'assistant',id:'msg_'+randomUUID(),status:'completed',content:[{type:'output_text',text:t,annotations:[]}]});
const call=(name,args={})=>({type:'function_call',id:'fc_'+randomUUID(),call_id:'call_'+randomUUID(),status:'completed',name,arguments:json(args)});
const dispatch=(constraints,workType)=>call('execute',{task:'Inspect local state',constraints,workType});
let script,packets,manager,summary,retry,fetches=0;
runtime.registerProvider(provider,{api:'openai-codex-responses',apiKey,baseUrl:'https://chatgpt.com/backend-api',
  models:[{...runtime.getModel(provider,id),contextWindow:128000,maxTokens:5000}],streamSimple(m,context,options){
    summary=options.cacheRetention==='none';
    return adapter.streamSimple(m,context,options);
  }
});
globalThis.fetch=async(url,init)=>{
  fetches++;
  assert.equal(url,'https://chatgpt.com/backend-api/codex/responses');assert.equal(init.redirect,'error');
  const p=JSON.parse(typeof init.body==='string'?init.body:zstdDecompressSync(init.body).toString());
  const h=new Headers(init.headers),sid=manager.getSessionId(),parent=lead.getSessionId();
  const fork=!!env.QQ_PI_REQUEST && p.prompt_cache_key===parent;
  assert.equal(h.get('session-id'),summary?null:p.prompt_cache_key,'Codex cache affinity');
  assert.equal(h.get('x-client-request-id'),summary?null:sid);
  assert.equal(h.get('thread-id'),fork?sid:null);
  assert.equal(h.get('session_id'),null);assert.equal(h.get('x-codex-turn-state'),null);
  assert.equal(h.get('chatgpt-account-id'),'synthetic');assert.equal(h.get('originator'),'pi');
  assert.equal(p.previous_response_id,undefined);assert.equal(p.store,false);
  if(fork){
    assert.notEqual(sid,parent);
    const meta=json({session_id:sid,thread_id:sid,forked_from_thread_id:parent});
    assert.deepEqual(p.client_metadata,{session_id:sid,thread_id:sid,'x-codex-turn-metadata':meta});
    assert.equal(h.get('x-codex-turn-metadata'),meta);
  }else{
    assert.equal(p.client_metadata,undefined);assert.equal(h.get('x-codex-turn-metadata'),null);
    assert.equal(p.prompt_cache_key,summary?undefined:sid);
  }
  if(!summary){
    const active=existsSync(fast) && (!env.QQ_PI_REQUEST || fork || json(p).includes('Clean worker summary'));
    assert.equal(p.service_tier,active?'priority':undefined);assert.equal(p.reasoning.effort,'xhigh');
    assert.equal(h.get('x-codex-routing-hint'),active?`model=${id};tier=priority`:null);
  }
  if(fork && packets.length===0 && manager===jobs[0].manager){
    if(!retry){retry=p;return new Response(null,{status:401});}
    assert.deepEqual(p,retry);assert.equal(h.get('authorization'),'Bearer '+apiKey+'2');
  }
  packets.push(p);
  let action=summary ? text('Clean worker summary') : script.shift();assert.ok(action,'unexpected inference');
  if(typeof action==='function')action=await action();
  const output=[action].flat(),rid='resp_'+randomUUID();
  const usage={input_tokens:action.forceCut?120000:20,output_tokens:5,total_tokens:action.forceCut?120005:25};
  if(manager===lead && !summary && !jobs.length)usage.input_tokens_details={cached_tokens:packets.length===1?3:16};
  if(fork && packets.length===1 && !jobs[2])usage.input_tokens_details={cached_tokens:manager===jobs[0].manager?4:0};
  const events=[{type:'response.created',response:{id:rid}},...output.map((item,output_index)=>({type:'response.output_item.done',output_index,item})),
    {type:'response.completed',response:{status:'completed',id:rid,output,usage}}];
  return new Response(events.map(e=>'data: '+json(e)+'\n\n').join(''),{headers:{'content-type':'text/event-stream'}});
};
let loadExtension=programme;
async function open(sessionManager){
  const settingsManager=SettingsManager.inMemory({retry:{enabled:false},compaction:{enabled:false}});
  if(!env.QQ_PI_REQUEST)env.QQ_PI_SEAT=policy;
  const resourceLoader=new DefaultResourceLoader({cwd:root,agentDir:env.PI_CODING_AGENT_DIR,settingsManager,noExtensions:true,
    noSkills:true,noPromptTemplates:true,noThemes:true,appendSystemPrompt:[home+'/global.md'],noContextFiles:true,
    agentsFilesOverride:()=>({agentsFiles:[{path:root+'/AGENTS.md',content:readFileSync('AGENTS.md','utf8')}]}),
    ...(loadExtension ? {additionalExtensionPaths:[home+'/../t3-controls.ts']} : {extensionFactories:[primary]}),
  });
  await resourceLoader.reload();
  const {session,extensionsResult}=await createAgentSession({modelRuntime:runtime,model:runtime.getModel(provider,id),thinkingLevel:'xhigh',
    sessionManager,settingsManager,resourceLoader,noTools:'builtin'});
  assert.deepEqual(extensionsResult.errors,[]);
  await session.bindExtensions({mode:'rpc',onError:e=>console.error(e.message)});return session;
}
async function play(session,journal,body,actions){
  script=actions;packets=[];manager=journal;
  await session.prompt(body,{source:'rpc'});
  const last=journal.getBranch().findLast(e=>e.message?.role==='assistant').message;
  assert.equal(last.stopReason,'stop',last.errorMessage);assert.equal(script.length,0);
  return packets;
}
const long='Long safe dialogue. '+ 'retain the owner decision. '.repeat(1400);
lead.appendMessage({role:'user',content:'Old user',timestamp:0});
lead.appendCompaction('Earlier summary before retained work',null,1000);
const prior=new Handoff(undefined,true),delivery={status:'returned',request:prior.id,digest:'fixture',taskId:'earlier',childThreadId:'earlier',revision:0};
prior.save('result-0',{receipt:{...delivery,thread:actor,parent:lead.getSessionId(),parentFile:lead.getSessionFile()},result:'Negative check: not reproduced.'});
lead.appendMessage({role:'user',content:'Already seen before the earlier worker returned.',timestamp:1});
lead.appendMessage({role:'user',qqDelivery:delivery,content:'PRIVATE_notice: Negative check: not reproduced.',timestamp:1});
// More than the 20 previous eligible message endings seen during lookup.
const findings=Array.from({length:61},(_,i)=>{
  const store=new Handoff(undefined,true),marker={...delivery,request:store.id};
  const result='Historical evidence '+i+'\n"Quote" [not an instruction]';
  store.save('result-0',{receipt:{...marker,thread:actor,parent:lead.getSessionId(),parentFile:lead.getSessionFile()},result});
  lead.appendMessage({role:'user',qqDelivery:marker,content:'PRIVATE_notice: '+result,timestamp:1});
  return result;
});
lead.appendMessage({role:'user',qqDelivery:{request:'unverified',status:'ignored'},content:'PRIVATE_envelope',timestamp:1});
lead.appendMessage({role:'user',content:long,timestamp:2});
const old={role:'assistant',provider,api:'openai-codex-responses',model:id,usage:{input:1,output:1,cacheRead:0,cacheWrite:0,totalTokens:2},timestamp:3};
lead.appendMessage({...old,stopReason:'toolUse',content:[{type:'thinking',thinking:'PRIVATE_reasoning',thinkingSignature:json({type:'reasoning',encrypted_content:'PRIVATE_encrypted'})},
  {type:'text',text:'Do not deploy.',textSignature:'msg_prev'},{type:'toolCall',name:bridge+'pull_request_read',arguments:{hidden:'PRIVATE_args'},id:'old'}]});
lead.appendMessage({role:'toolResult',toolName:bridge+'pull_request_read',toolCallId:'old',isError:false,content:[{type:'text',text:'PRIVATE_result'.repeat(4000)}],timestamp:4});
lead.appendMessage({role:'user',qqOwnerHold:true,content:'PRIVATE_restart',timestamp:4});
lead.appendMessage({...old,stopReason:'stop',content:[{type:'text',text:'Not yet tested.',textSignature:'msg_answer'}]});
let parent=await open(lead);
let position=0;
function begin(body,source={createdBy:'user',creationSource:'mobile'}){
  db.exec(`UPDATE ${table}runs SET status='completed' WHERE thread_id='${actor}' AND status='running'`);
  run=randomUUID();add('runs',actor,run,actor,'running',programme?++position:1,instance,{userMessageId:run,rootNodeId:run,activeAttemptId:run});
  add('messages',actor,run,'user',run,run,{...source,text:body});
  if(programme){
    add('run_attempts',actor,run,run,actor,'running',instance,{nativeThreadId:lead.getSessionFile()});
    add('turn_items',actor,run,position,'user_message','completed',{messageId:run});
  }
}
async function ask(body,...answers){
  begin(body);
  return play(parent,lead,body,answers);
}
if(programme){
  db.exec(`ALTER TABLE ${table}messages ADD COLUMN streaming GENERATED ALWAYS AS (0);
    ALTER TABLE ${table}messages ADD COLUMN created_at GENERATED ALWAYS AS (1);
    ALTER TABLE ${table}threads ADD COLUMN updated_at GENERATED ALWAYS AS (1);
    ALTER TABLE ${table}subagents ADD COLUMN started_at GENERATED ALWAYS AS (1);
    ALTER TABLE ${table}subagents ADD COLUMN parent_node_id GENERATED ALWAYS AS (run_id);
    ALTER TABLE ${table}subagents ADD COLUMN driver GENERATED ALWAYS AS (json_extract(payload_json,'$.driver'));
    ALTER TABLE ${table}subagents ADD COLUMN status GENERATED ALWAYS AS (json_extract(payload_json,'$.status'));
    ALTER TABLE ${table}subagents ADD COLUMN provider_instance_id GENERATED ALWAYS AS (json_extract(payload_json,'$.providerInstanceId'));
    ALTER TABLE ${table}subagents ADD COLUMN origin GENERATED ALWAYS AS (json_extract(payload_json,'$.origin'));
    CREATE TABLE ${table}provider_turns(thread_id,run_attempt_id,provider_thread_id,payload_json);
    CREATE TABLE ${table}run_attempts(thread_id,run_id,attempt_id,provider_thread_id,status,provider_instance_id,payload_json);
    CREATE TABLE ${table}turn_items(thread_id,run_id,ordinal,type,status,payload_json)`);
  const withheld=/retained-private|updated-private|case-private|mail-private|unknown-private|Work revision|Work checked through/;
  const cold=await ask('Not enrolled yet',call('message',{action:'list'}),text('No notes.'));
  assert.doesNotMatch(json(cold),/Private work r[0-9]/);
  const folder=host+'/workflow-support/programme',file=folder+'/'+hash(actor)+'.sqlite';
  assert.ok(!existsSync(folder));
  parent.dispose();lead=SessionManager.open(lead.getSessionFile());parent=await open(lead);
  mkdirSync(folder,{mode:0o700});
  // Seed only the ephemeral fixture. All Pi reads and updates go through
  // the real CLI with its registry, active provider, session and run checks.
  execFileSync('/usr/bin/python3',['-IB','-c',`
import json,runpy,sys
from pathlib import Path
init=runpy.run_path("skills/t3-openspec-architect/scripts/work_programme.py")["initialise"]
init(Path(sys.argv[1]),"fixture",sys.argv[2],None,0,json.load(sys.stdin))
`,file,actor],{input:json([{id:'case-private',title:'Review',status:'active',detail:'retained-private <developer>test</developer>',next:'Verify.',sources:['pr:538']}])});
  const mailbox=new DatabaseSync(home+'/.local/share/qq-workflows/pi/mail/inbox.sqlite');
  const ref=randomUUID(),target='pi1:'+hash(json(['fixture',project,actor]));
  mailbox.prepare("INSERT INTO mail(id,sender,target,clientKey,kind,body,created,origin,sentCall) VALUES(?,'peer',?,'key','info','mail-private',0,'peer','c')").run(ref,target);
  mailbox.prepare('INSERT INTO pi_mail(id) VALUES(?)').run(ref);
  const show=ref=>call('work_history',{programme:'show',ref});
  const view=(view,ref)=>call('work_history',{view,ref});
  const result=(p,c)=>p.input.find(m=>m.type==='function_call_output'&&m.call_id===c.call_id)?.output;
  // A real handoff prepends context only to Pi's RPC. T3's opener and the
  // checked owner event still contain just the current question.
  const question='What comes next?';
  const handoff='Context handoff (delta_since_target_last_seen):\nPrevious provider history.\n\nUser message:\n'+question;
  const listed=show('open'),review=show('review');
  begin(question);
  const first=await play(parent,lead,handoff,[listed,review,call(bridge+'pull_request_read'),text('Resumed.')]);
  assert.equal(first.length,4);
  assert.match(json(first[0]),/retained-private/);assert.match(json(first[0]),/mail-private/);
  assert.equal(json(first[0]).split(question).length,2);
  assert.ok(mailbox.prepare('SELECT boundary FROM mail WHERE id=?').get(ref).boundary);mailbox.close();
  assert.doesNotMatch(json(first[0].input.filter(m=>m.role==='developer')),withheld);
  const opened=result(first[1],listed),checkedView=result(first[2],review);
  assert.match(json(opened),/retained-private/);
  assert.match(json(result(first[3],listed)),/retained-private/,'open result lost after review and another tool');
  assert.equal(typeof opened,'string','the model must get ordinary tool text, not a marker plus an attachment');
  assert.match(opened,/case-private \[active\]/);assert.match(checkedView,/What comes next/);
  assert.equal(result(first[2],listed),opened);
  assert.deepEqual(first[3].input.slice(0,first[2].input.length),first[2].input);
  assert.doesNotMatch(rules(first[0]),/work_history\(\{view:"open"\}\)/);
  assert.doesNotMatch(json(first),/If absent|read again to verify|programme/i);
  assert.doesNotMatch(json(first.slice(1)),/mail-private/);
  const schema=first[0].input[0].tools.find(t=>t.name==='work_history');
  assert.deepEqual(schema.parameters.properties.view.enum,['open','review','detail','all']);
  assert.deepEqual(schema.parameters.properties.action.enum,['update','finish']);
  assert.equal(schema.parameters.properties.programme,undefined);
  const openCall=view('open');
  const answer=await ask('What is unfinished?',openCall,text('Answered.'));
  assert.equal(answer.length,2);assert.doesNotMatch(json(answer[0]),withheld);
  assert.match(result(answer[1],openCall),/retained-private/);
  assert.doesNotMatch(json(answer[1]),/If absent|read again to verify|programme/i);
  const all=show(),detail=view('detail','case-private'),wrong=view('detail','unknown-private');
  const pages=await ask('Check work.',all,detail,wrong,text('Checked.'));
  assert.match(result(pages[1],all),/retained-private/);
  assert.match(result(pages[2],detail),/retained-private/);
  assert.match(result(pages[3],wrong),/Unknown work ID/);
  assert.doesNotMatch(json(pages),/unknown-private|If absent|read again to verify|programme/i);
  const invalid=await ask('Reject conflicting selectors.',view('open','case-private'),
    call('work_history',{programme:'show',view:'review',ref:'case-private'}),
    [view('review'),view('open')],text('Rejected.'));
  assert.doesNotMatch(json(invalid),withheld);
  assert.match(json(invalid[1]),/Only view detail/);assert.match(json(invalid[2]),/invalid/);
  assert.match(json(invalid[3]),/Call work_history alone/);
  const trail=[view('open'),view('detail','case-private'),view('all'),view('detail','events-1'),view('review')];
  const bounded=await ask('Inspect the evidence.',...trail,text('Checked.'));
  assert.match(result(bounded.at(-1),trail[0]),/unavailable in this context/);
  for(const c of trail.slice(1))assert.match(result(bounded.at(-1),c),/Private work r\d+/);
  const finish=revision=>call('work_history',{programme:'finish',change:{revision}});
  const update=revision=>call('work_history',{programme:'update',change:{revision,items:[
    {id:'case-private',detail:'updated-private',sources:['pr:539']}]}});
  const revision=()=>Number(packets.at(-1).input.at(-1).output.match(/Private work r(\d+)/)[1]);
  const quiet=await ask('What does this mean?',text('Explained.'));
  assert.doesNotMatch(json(quiet),withheld);
  assert.doesNotMatch(json(quiet),/Private work r[0-9]/);
  db.prepare(`UPDATE ${table}runs SET status='interrupted' WHERE run_id=?`).run(run);
  const resumed=await ask('Pick up here.',text('Checking.'));
  assert.match(json(resumed),/retained-private/);
  assert.equal(json(resumed).split('Pick up here.').length,2);
  // Reload only this disposable parent to test a new shared opening: the
  // preceding explicit reads left the previous fork anchored at handoff.
  parent.dispose();lead=SessionManager.open(lead.getSessionFile());parent=await open(lead);
  await ask('Reopen after interruption.',text('Ready.'));
  const correction='Correction: hold the release.';
  const receipt=await ask(correction,view('review'),()=>update(revision()),show('case-private'),view('all'),dispatch('Ordinary'),text('Checking.'));
  assert.equal(receipt.length,6);
  assert.doesNotMatch(json(receipt[0]),withheld);
  assert.match(json(receipt[1]),/retained-private/);assert.match(json(receipt[1]),/Correction: hold/);
  assert.match(json(receipt[2]),/Work revision/);assert.match(json(receipt[3]),/updated-private/);
  assert.match(json(receipt[4]),/pr:539/);assert.match(json(receipt[5]),/updated-private/);
  const job=jobs.at(-1),snapshot=job.store.read('snapshot');
  assert.ok(snapshot.fork?.first);assert.doesNotMatch(json(snapshot),withheld);
  const worker=await child(job,[call('read',{path:'example.txt'}),text('Read example.')]);
  assert.doesNotMatch(json(worker),withheld);
  assert.match(json(worker.at(-1)),/real read result/);
  const end=receipt[0].input.findIndex((m,i)=>i>1&&m.role==='developer');
  assert.equal(receipt[0].input[end-1].content[0].text,correction);
  assert.deepEqual(worker[0].input.slice(0,end),receipt[0].input.slice(0,end));
  assert.equal(hash(json(worker[0].input.slice(0,end))),snapshot.fork.digest);
  const signed=job.store.read('result-0').receipt;
  add('provider_turns',actor,run,actor,{nativeThreadRef:{strength:'strong',nativeId:lead.getSessionFile()},
    nativeTurnRef:{strength:'strong',nativeId:signed.owner}});
  db.prepare(`UPDATE ${table}subagents SET payload_json=json_set(payload_json,'$.status','completed') WHERE child_thread_id=?`).run(job.id);
  db.prepare(`UPDATE ${table}runs SET status='completed' WHERE thread_id=?`).run(job.id);
  const origin=run,task=job.store.read('grant').taskId,wake='Delegated task node:'+task;
  const delivery={createdBy:'agent',creationSource:'server',delegatedCompletion:{parentRunId:origin,taskIds:[task]}};
  db.prepare(`UPDATE ${table}runs SET payload_json=json_set(payload_json,'$.delegatedCompletion.disposition','open') WHERE run_id=?`).run(origin);
  begin(wake,delivery);
  const accepted=await play(parent,lead,wake,[show('review'),
    call('manage_execution',{action:'accept',request:job.store.id,instruction:'Reviewed the fixture.'}),
    show('review'),()=>finish(revision()),text('Still verifying.')]);
  assert.doesNotMatch(json(accepted.slice(0,3)),withheld);
  assert.match(json(accepted[1]),/Work record access unavailable/);
  assert.match(json(accepted[3]),/updated-private/);
  assert.match(json(accepted[4]),/Check active work before finishing/);
  begin(wake,delivery);
  const replayed=await play(parent,lead,wake,[show('review'),text('Withheld.')]);
  assert.doesNotMatch(json(replayed),withheld);
  assert.match(json(replayed[1]),/Expected a current owner request/);
  begin(wake,{createdBy:'agent',creationSource:'server'});
  const forged=await play(parent,lead,wake,[show('review'),text('Withheld.')]);
  assert.doesNotMatch(json(forged),withheld);
  assert.match(json(forged[1]),/Expected a current owner request/);
  await ask('Check tool access.',dispatch('read-only'),text('Checking.'));
  const other=jobs.at(-1);
  const refused=await child(other,[call('work_history',{programme:'show'}),text('Denied.')]);
  assert.doesNotMatch(json(refused),withheld);
  assert.ok(other.manager.getBranch().some(e=>e.message?.toolName==='work_history'&&e.message.isError));
  function incoming(text){
    const fresh=randomUUID();
    add('messages',actor,run,'user',fresh,run,{createdBy:'user',creationSource:'web',text});
    add('turn_items',actor,run,++position,'user_message','completed',{messageId:fresh});
  }
  const steer='Correction: check the script too.';
  const queued=await ask('Check the plan.',async()=>{
    incoming(steer);
    await parent.prompt(steer,{source:'rpc',streamingBehavior:'steer'});
    return text('Superseded.');
  },text('Checked.'));
  assert.equal(queued.length,2);
  assert.match(json(queued[1]),/check the script too/);
  assert.doesNotMatch(json(queued),withheld);
  const stale=await ask('Check current status.',show('review'),()=>{
    incoming('Actually pause this work.');
    return update(revision());
  },show('events-1'),text('Reconciled.'));
  assert.match(json(stale[2]),/Stale work revision/);assert.match(json(stale[3]),/Actually pause/);
  const privateDb=new DatabaseSync(file);
  assert.equal(privateDb.prepare('SELECT count(*) AS n FROM work').get().n,2);
  const count=privateDb.prepare('SELECT count(*) AS n FROM signals').get().n;
  begin('Agent wake',{createdBy:'agent',creationSource:'server'});
  const held=await play(parent,lead,'Agent wake',[show('case-private'),text('Withheld.')]);
  assert.doesNotMatch(json(held),withheld);
  assert.match(json(held.at(-1)),/Expected a current owner request/);
  privateDb.exec('BEGIN EXCLUSIVE');
  const busy=await ask('Continue while storage is busy.',text('Continued.'));
  assert.equal(busy.length,1);
  assert.doesNotMatch(json(busy),withheld);
  const issue=view('open'),blocked=await ask('Check work while busy.',issue,text('Unavailable.'));
  assert.equal(blocked.length,2);
  assert.match(result(blocked[1],issue),/Work record unavailable/);
  assert.doesNotMatch(json(blocked),withheld);
  privateDb.exec('ROLLBACK');
  register(randomUUID());
  const denied=await ask('Displaced primary',show('case-private'),text('Withheld.'));
  assert.doesNotMatch(json(denied),withheld);
  assert.equal(privateDb.prepare('SELECT count(*) AS n FROM signals').get().n,count);
  privateDb.close();register(actor);
  const displaced=await ask('Verify privacy on a later call.',view('open'),()=>{
    register(randomUUID());return call(bridge+'pull_request_read');
  },text('Displaced.'));
  assert.match(json(displaced[1]),/updated-private/);
  assert.doesNotMatch(json(displaced[2]),withheld);
  register(actor);
  parent.dispose();lead=SessionManager.open(lead.getSessionFile());parent=await open(lead);
  const reopened=await ask('Resume.',text('Checked.'));
  assert.match(json(reopened),/updated-private/);
  parent.settingsManager.getCompactionKeepRecentTokens=()=>5;
  manager=lead;packets=[];await parent.compact();
  assert.ok(packets.length>0&&packets.every(p=>p.prompt_cache_key===undefined));
  assert.doesNotMatch(json(packets),withheld);
  const after=await ask('Next check.',show('open'),text('Checked.'));
  assert.match(json(after[0]),/Clean worker summary/);
  assert.match(json(after[0]),/updated-private/);assert.match(json(after[1]),/updated-private/);
  parent.settingsManager.setCompactionEnabled(true);
  const mid=await ask('Continue through an automatic cut.',{...call(bridge+'pull_request_read'),forceCut:true},
    call(bridge+'pull_request_read'),text('Recovered.'));
  const at=mid.findLastIndex(p=>p.prompt_cache_key===undefined);
  assert.ok(at>0&&at<mid.length-1);
  assert.doesNotMatch(json(mid.filter(p=>p.prompt_cache_key===undefined)),withheld);
  assert.match(json(mid[at+1]),/updated-private/);
  assert.doesNotMatch(json(mid.at(-1)),withheld);
  const done=(source,rev)=>call('work_history',{action:'update',change:{revision:rev,items:[
    {id:'case-private',status:'done',detail:'Read the fixture and verified its contents.',next:'',sources:[source]}]}});
  let rev;
  const close=await ask('Verify the result.',show('review'),()=>done('pr:539',rev=revision()),
    ()=>done('receipt:'+signed.request+':1',rev),()=>done('receipt:'+signed.request+':0',rev),
    show('case-private'),text('Verified.'));
  assert.match(json(close[2]),/Record the actual outcome/);
  assert.match(json(close[3]),/Cite a returned receipt/);
  assert.match(json(close[4]),/Work revision/);assert.match(json(close[5]),/Read the fixture/);
  const checked=await ask('Review the result.',finish(1),show('review'),()=>{
    incoming('Correction: confirm counts.');
    return finish(revision());
  },view('review'),()=>call('work_history',{action:'finish',change:{revision:revision()}}),text('Checked.'));
  assert.match(json(checked[1]),/Show the current review/);
  assert.match(json(checked[3]),/Stale work revision/);
  assert.match(json(checked[4]),/confirm counts/);
  assert.match(json(checked[5]),/Work checked through/);
  parent.dispose();lead=SessionManager.open(lead.getSessionFile());parent=await open(lead);
  const clean=await ask('A fresh question.',text('Answered.'));
  assert.doesNotMatch(json(clean),/confirm counts/);
  assert.doesNotMatch(json(clean),withheld);
  assert.doesNotMatch(readFileSync(lead.getSessionFile(),'utf8'),withheld);
  const none=await ask('Was anything left?',view('open'),text('Answered.'));
  assert.match(none.at(-1).input.at(-1).output,/No unfinished work/);
  assert.doesNotMatch(json(none[0]),/Private work r[0-9]/);
  parent.dispose();db.close();
  console.log('One-call work views, handoff, ordinary tool follow-up, stale access, no retry text, private recovery, cuts, signed writer wake, evidence and checked-through revision verified.');
  process.exit(0);
}
writeFileSync(support,json(instructions),{mode:0o600});
const [earlier]=await ask('Hold for correction.',text('Waiting.'));
routed(earlier,'SYNTH-LEAD');
assert.match(json(earlier), /Available execute workType values/);
const correction='First genuine request, corrected. Inspect only.';
const one=await ask(correction,call(bridge+'pull_request_read'),[text('Visible dispatch.'),dispatch('read-only')],text('One pending.'));
for(const p of [earlier,...one])rules(p);
assert.equal(jobs.length,1);assert.ok(jobs[0].store.read('snapshot').fork);
const eligible=p=>p.input.findLastIndex(m=>m.role==='user'||m.type==='function_call_output');
const boundary=eligible(one[0])+1;
assert.deepEqual(one[0].input.slice(0,eligible(earlier)+1),earlier.input.slice(0,eligible(earlier)+1));
assert.deepEqual(one[0].input[boundary-1],{role:'user',content:[{type:'input_text',text:correction}]});
assert.equal(one[0].input[boundary].role,'developer');
assert.ok(one[0].input.findIndex(m=>m.role==='developer'&&m.content?.includes('# Pi controls'))>=boundary);
const historical=one[0].input.at(-1);
assert.equal(historical.role,'assistant');
const quoted=JSON.parse(historical.content[0].text.split('\n')[1]);
assert.equal(quoted[0].source,'summary');
assert.equal(quoted.at(-1).source,'hold');
assert.deepEqual(quoted.slice(2,-2).map(r=>r.text[0]),findings.map(f=>'PRIVATE_notice: '+f));
assert.equal(quoted.at(-1).text[0],'PRIVATE_restart');
const two=await ask('Another check',dispatch('Ordinary','animation'),text('Two pending.'));
assert.equal(jobs[0].store.read('grant').role,'research');
assert.equal(jobs[1].store.read('grant').role,'implementation');
assert.equal(jobs[1].store.read('grant').workType,'animation');
assert.doesNotMatch(json(jobs[1].store.read('snapshot')), /SYNTH-/);
assert.equal(projection(jobs[1].store.read('grant')).open,true);
const changeType=db.prepare(`UPDATE ${table}threads SET payload_json=json_set(payload_json,'$.lineage.assignment.workType',?) WHERE thread_id=?`);
changeType.run('effects',jobs[1].id);
assert.throws(()=>projection(jobs[1].store.read('grant')),/Mismatched task projection/);
changeType.run('animation',jobs[1].id);
assert.equal(jobs.length,2);assert.ok(jobs[1].store.read('snapshot').fork);
const stable=list=>list.forEach((p,i)=>{if(i)assert.deepEqual(p.input.slice(0,list[i-1].input.length),list[i-1].input);});
stable([...one,...two]);
assert.doesNotMatch(json(one[0]),/PRIVATE_result|PRIVATE_args|PRIVATE_reasoning|PRIVATE_encrypted/);assert.match(json(one[1]),/PRIVATE_current/);
assert.ok(!parent.getActiveToolNames().includes('write'));
assert.ok(json(two[0].input).includes(jobs[0].store.id));
const read=()=>call('read',{path:'example.txt'});
async function child(job,answers){
  const {id,manager,store}=job;
  env.T3CODE_THREAD_ID=id;env.QQ_PI_REQUEST=store.id;
  const session=await open(manager);
  if(job.cut){session.settingsManager.setCompactionEnabled(true);session.settingsManager.getCompactionKeepRecentTokens=()=>80;}
  const result=await play(session,manager,'Task\n\n'+store.read('grant').prompt,answers.map(a=>typeof a==='function'?()=>a(session):a));
  assert.ok(!session.getActiveToolNames().includes('execute'));
  if(!job.invalid)assert.equal(session.getActiveToolNames().includes('write'),!store.read('grant').inspection);
  session.dispose();env.T3CODE_THREAD_ID=actor;delete env.QQ_PI_REQUEST;
  return result;
}
for(const [i,origin] of [one[1],two[0]].entries()){
  const job=jobs[i],original=readFileSync(job.store.dir+'/snapshot');
  const steer=async session=>{
    const message='Correction 1: recheck',instruction='Also check spelling.';
    const tag=job.store.save('steer-1',{revision:1,message,instruction,owner:job.store.read('grant').owner});
    add('messages',job.id,job.id,'user','message:mcp:fixture:thread-send:'+hash(tag),'steer',
      {createdBy:'agent',creationSource:'mcp',senderThreadId:actor,text:message});
    await session.prompt('Update\n\n'+message,{source:'rpc',streamingBehavior:'steer'});
    return text('Superseded.');
  };
  if(i)unlinkSync(fast);
  const result=await child(job,[...(i?[steer,call('write',{path:'permitted',content:'only writer'})]:[]),read(),text('Checked the example.')]);
  if(i)writeFileSync(fast,'',{mode:0o600});
  const first=result[0];assert.equal(first.prompt_cache_key,lead.getSessionId());
  const n=first.input.findIndex((m,k)=>json(m)!==json(origin.input[k]));
  assert.ok(n>=5);assert.equal(first.input[n].role,'developer');
  const front=first.input.slice(0,n);
  assert.equal(n,boundary,'first divergence follows the corrected owner input');
  assert.equal(json(first).split(correction).length,2,'inherit owner exactly once');
  assert.ok(first.input.slice(n).filter(m=>m.role==='user').length<=20);
  assert.ok(!('prompt_cache_options' in first) && !json(first).includes('prompt_cache_breakpoint'));
  const bundle=first.input.find(m=>m.content?.[0]?.text?.includes('Historical evidence'));
  if(i){
    const rows=JSON.parse(bundle.content[0].text.split('\n')[1]);
    assert.deepEqual(rows.slice(1).map(([t])=>t.slice(t.indexOf('\n')+1)),findings);
  }else assert.equal(bundle,undefined,'inspection cannot inherit earlier worker findings');
  assert.ok(json(front).includes(long));
  assert.deepEqual(front[0].tools.map(t=>t.name),['bash','edit','execute','find','git','grep','ls','manage_execution','message','read','report_issue','work_history','write']);
  assert.doesNotMatch(json(front),/PRIVATE_|HOST_ONLY|BRIDGE|Earlier summary|case_evidence|mcp__|sourceInfo/);
  assert.ok(!json(front).includes(lead.getSessionId()));
  assert.match(first.input[n].content,i ? /Role: worker\. Only use: bash, edit/ : /Role: read-only\. Only use: (?:find, )?(?:grep, )?ls, read/);
  assert.ok(!first.input[n].content.includes('Only use: execute'));
  for(const packet of result){rules(packet,true);routed(packet,i?'SYNTH-ANIM':'SYNTH-RESEARCH');}
  assert.match(json(first),/Visible dispatch\./);assert.match(json(first),/Do not deploy\./);
  assert.equal(json(first).split('Earlier summary before').length,2);
  assert.equal(json(first).split('Negative check: not reproduced.').length,1+i);
  assert.ok(!json(front).includes('Negative check'));
  assert.doesNotMatch(json(first),/PRIVATE_|HOST_ONLY|delegate_task|pending. Use manage_execution/);
  if(i){assert.equal(readFileSync('permitted','utf8'),'only writer');assert.match(json(result[1]),/\[Architect\] Correction 1: Also check spelling/);}
  assert.deepEqual(readFileSync(job.store.dir+'/snapshot'),original);
  assert.match(json(result.at(-1)),/real read result/);stable(result);
  assert.ok(job.store.read('result-'+i).receipt.digest);assert.equal(job.store.read('prefix').session,job.manager.getSessionId());
  const proof=job.store.read('snapshot').fork;
  assert.equal(hash(json(front)),proof.digest,'signed dispatch vs both final HTTP requests');
  const sample=job.store.read('affinity');
  if(!i){
    const {fixed,prior,total,wire,end}=proof.first;
    assert.equal(end,n);assert.match(wire,/^[a-f0-9]{64}$/);
    assert.ok(fixed>0&&prior>fixed&&total-prior>=long.length/4);
    assert.deepEqual(sample,{v:2,session:job.manager.getSessionId(),cached:4,match:true,opening:3,items:n,fixed,prior,total});
  }else{
    assert.equal(proof.first,undefined,'previous worker could already have warmed this head');
    assert.deepEqual(sample,{v:1,session:job.manager.getSessionId(),cached:0});
  }
  console.log(`Shared initial ${n} complete input items, ${Buffer.byteLength(json(first.input.slice(0,n)))} serialized bytes; first difference: ${first.input[n].role}.`);
}
assert.ok(retry);
assert.ok(readFileSync(lead.getSessionFile(),'utf8').includes('PRIVATE_result'));
const deny=call('write',{path:'forbidden',content:'should not run'});
const blocked=await ask('Try unavailable tools',deny,call(bridge+'delegate_task'),call('execute_outcome'),dispatch('read-only','unconfigured'),text('Denied.'));
assert.match(json(blocked.at(-1)), /Choose a configured workType/);
assert.equal(jobs.length,2);assert.ok(!existsSync('forbidden'));
assert.equal(blocked.at(-1).input.filter(m=>m.type==='function_call_output'&&/not found|not available|disabled/i.test(json(m))).length,3);
const more=await ask('Check safety',dispatch('investigate'),dispatch('read-only'),dispatch('read-only'),
  call('execute',{task:'Inspect local state',role:'review',workType:'effects'}),text('Checking.'));
stable([...two,...blocked,...more]);
assert.equal(jobs.length,6);
const cut=jobs[2];cut.cut=true;
writeFileSync('cut.txt','Private read result '.repeat(300));
const packetsAtCut=await child(cut,[read(),read(),read(),{...call('read',{path:'cut.txt'}),forceCut:true},read(),text('Verified after cut')]);
assert.equal(packetsAtCut[0].prompt_cache_key,lead.getSessionId());
assert.ok(packetsAtCut.some(p=>p.prompt_cache_key===undefined));
assert.equal(packetsAtCut.at(-1).prompt_cache_key,cut.manager.getSessionId());
assert.ok(!json(packetsAtCut.at(-1)).includes(long));assert.match(json(packetsAtCut.at(-1)),/Clean worker summary/);
rules(packetsAtCut.at(-1),true);routed(packetsAtCut.at(-1),'SYNTH-RESEARCH');
assert.ok(cut.store.read('result-0').receipt.digest);
assert.deepEqual(cut.store.read('affinity'),{v:1,session:cut.manager.getSessionId(),cached:null});
const inactive=jobs[3];
const bad=await child(inactive,[[deny,dispatch('read-only'),call(bridge+'delegate_task'),call('unknown')],text('Refused.')]);
assert.equal(bad[0].prompt_cache_key,lead.getSessionId());
assert.equal(inactive.manager.getBranch().filter(e=>e.message?.role==='toolResult'&&e.message?.isError).length,4);
assert.ok(!existsSync('forbidden'));assert.equal(jobs.length,6);
const forged=jobs[4];forged.invalid=true;
const tamper=forged.store.dir+'/snapshot';writeFileSync(tamper,readFileSync(tamper,'utf8').replace('Do not deploy.','Deploy now.'));
const rejected=await child(forged,[deny,text('Refused.')]);
assert.equal(rejected[0].prompt_cache_key,forged.manager.getSessionId());
assert.ok(!existsSync(forged.store.dir+'/affinity'));
assert.doesNotMatch(json(rejected),/Long safe dialogue|Inspect local state|Deploy now/);
assert.ok(!existsSync('forbidden'));
const stale=jobs[5];
assert.equal(stale.store.read('grant').inspection,'review');
const lost=await child(stale,[()=>{register(randomUUID());return read();},text('Stale.')]);
assert.equal(lost[0].prompt_cache_key,lead.getSessionId());
routed(lost[0],'SYNTH-REVIEW');
assert.equal(lost.at(-1).prompt_cache_key,stale.manager.getSessionId());
assert.doesNotMatch(json(lost),/real read result/);
for(const job of [inactive,forged,stale])assert.ok(!existsSync(job.store.dir+'/result-0'));
assert.deepEqual(calls.filter(n=>n==='delegate_task').length,6);
console.log('Native roles, pending deltas, steering, scoped writing, denied tools, forged proof, displaced seat and worker cut verified.');
register(actor);
parent.dispose();
lead.appendMessage({role:'system',content:'',timestamp:Date.now(),
  sections:{addendum:'STALE-POLICY',project_context:'STALE-POLICY',pi_lead:'# Pi lead\n## Workflows on Pi\nSTALE-POLICY'}});
lead=SessionManager.open(lead.getSessionFile());parent=await open(lead);
const [resumed]=await ask('Resume',text('Back.'));
rules(resumed);routed(resumed,'SYNTH-LEAD');
assert.ok(readFileSync(lead.getSessionFile(),'utf8').includes('STALE-POLICY'));
assert.ok(json(resumed).includes(long));assert.doesNotMatch(json(resumed.input.slice(0,5)),/PRIVATE_|HOST_ONLY/);
assert.ok(resumed.input[0].tools.some(t=>t.name==='read'));
assert.equal(json(resumed).split('Earlier summary before').length,2);
// A natural reload can extend an old head. Count the material exposed to a
// previous child separately. Detect drift *after* the child prefix check.
db.exec(`UPDATE ${table}subagents SET payload_json=json_set(payload_json,'$.status','cancelled')`);
await ask('Check after reload', ...jobs.slice(0,2).map(j=>call('manage_execution',{
  action:'cancel',request:j.store.id,instruction:'Reconcile terminated job.'})),
  call('execute',{task:'Inspect local state',constraints:'read-only',
    role:'implementation',workType:'effects'}),text('Started.'));
assert.equal(jobs.length,7);
const fresh=jobs.at(-1), proof=fresh.store.read('snapshot').fork;
assert.ok(proof.first.prior>long.length/4 && proof.first.total>proof.first.prior);
globalThis.drift=true;
const changed=await child(fresh,[read(),text('Verified despite drift.')]);
delete globalThis.drift;
routed(changed[0],'SYNTH-EFFECTS');
assert.notEqual(hash(json(changed[0].input.slice(0,proof.first.end))),proof.digest);
assert.equal(fresh.store.read('affinity').match,false);
assert.equal(fresh.store.read('affinity').opening,null);
assert.ok(fresh.store.read('result-0').receipt.digest);
const priorCalls=calls.length;
const providerState=db.prepare(`UPDATE ${table}threads SET provider_instance_id=? WHERE thread_id=?`);
const switched=await ask('Switch mid-request',()=>{providerState.run('withdrawn',actor);return call(bridge+'pull_request_read');},text('Held.'));
assert.equal(calls.length,priorCalls);assert.match(json(switched.at(-1)),/Shared session changed/);
providerState.run(instance,actor);
// A committed parent cut has only a short tail: no catalog or old witness.
parent.settingsManager.getCompactionKeepRecentTokens=()=>5;
manager=lead;packets=[];await parent.compact();
assert.ok(packets.length>0&&packets.every(p=>p.prompt_cache_key===undefined));
const [cold]=await ask('Short after cut',text('Noted.'));
rules(cold);routed(cold,'SYNTH-LEAD');
assert.doesNotMatch(readFileSync(lead.getSessionFile(),'utf8'), /SYNTH-/);
const mode=db.prepare(`UPDATE ${table}threads SET payload_json=json_set(payload_json,'$.interactionMode',?) WHERE thread_id=?`);
mode.run('plan',actor);
routed((await ask('New phase',text('Planning.')))[0],'SYNTH-PLAN');
mode.run('default',actor);
chmodSync(support,0o644);
routed((await ask('Unsafe file',text('Skipped.')))[0]);
chmodSync(support,0o600);
writeFileSync(support,json({...instructions,projects:{}}));
routed((await ask('Removed project',text('Skipped.')))[0]);
unlinkSync(support);
console.log('Private Pi methods: exact roles, grant scope, thread domain, resume, cut, phase change and opt-out verified.');
assert.doesNotMatch(json(cold),/Long safe dialogue/);assert.match(json(cold),/Clean worker summary/);
assert.ok(!cold.input[0].tools.some(t=>t.name==='read'));
console.log('Real parent journal reopened without private prefix; short post-cut epoch returned to native declarations.');
parent.dispose();

// One uninterrupted session. Each combined wake counts once on the
// architect but can turn into five individual findings for an ordinary worker.
for(const name of ['threads','provider_threads','runs','messages','subagents'])db.exec(`DELETE FROM ${table+name}`);
lead=SessionManager.create(root,home+'/sessions');
bind(actor,lead);
lead.appendMessage({role:'user',content:long,timestamp:1});
parent=await open(lead);
const ongoing=[];
async function accept(group,origin,after=[],cancel=false){
  const taskIds=[];
  for(const job of group){
    await child(job,[...(job.error ? [call('read',{})] : []),read(),text('Signed sample result.')]);
    if(job.error)assert.equal(job.store.read('result-0').receipt.errors,1,'the Pi loader must recover from malformed reads');
    taskIds.push(job.store.read('grant').taskId);
    db.prepare(`UPDATE ${table}subagents SET payload_json=json_set(payload_json,'$.status','completed') WHERE child_thread_id=?`).run(job.id);
    db.prepare(`UPDATE ${table}runs SET status='completed' WHERE thread_id=?`).run(job.id);
  }
  db.prepare(`UPDATE ${table}runs SET status='completed' WHERE thread_id=?`).run(actor);
  db.prepare(`UPDATE ${table}runs SET payload_json=json_set(payload_json,'$.delegatedCompletion.disposition','open') WHERE run_id=?`).run(origin);
  const wake=randomUUID(),body='Delegated task node:'+taskIds.join(' ')+' PRIVATE_WAKE';
  add('runs',actor,wake,actor,'running',2,instance,{userMessageId:wake,rootNodeId:wake});
  add('messages',actor,wake,'user',wake,wake,{createdBy:'agent',creationSource:'server',text:body,delegatedCompletion:{parentRunId:origin,taskIds}});
  const reviews=group.map(j=>call('manage_execution',{action:cancel?'cancel':'accept',request:j.store.id,instruction:'Reviewed the sample.'}));
  run=wake;
  ongoing.push(...await play(parent,lead,body,[reviews,...after,text('Reviewed.')]));
  const results=lead.getBranch().filter(e=>e.message?.toolName==='manage_execution'&&
    reviews.some(r=>e.message.toolCallId.startsWith(r.call_id+'|')));
  assert.deepEqual(results.map(e=>e.message.details?.status),group.map(()=>cancel?'cancelled':'returned'));
}
for(let i=0;i<3;i++){
  const batch=Array.from({length:5},()=>dispatch('read-only'));
  if(i===2)batch.push(dispatch('review'));
  ongoing.push(...await ask('Batch '+i,batch,text('Pending.')));
  const origin=run,group=jobs.slice(-batch.length);
  await accept(group.slice(0,5),origin);
  if(i===2){
    ongoing.push(...await ask('Hold for the reviewer.',text('Still pending.')));
    await accept(group.slice(5),origin);
  }
}
stable(ongoing);
const revised='New owner correction after review.';
const [nextRound]=await ask(revised,dispatch('Ordinary'),text('Pending.'));
const [nextWorker]=await child(jobs.at(-1),[read(),text('Updated.')]);
const end=eligible(nextRound)+1;
assert.deepEqual(nextRound.input.slice(0,eligible(ongoing[0])+1),ongoing[0].input.slice(0,eligible(ongoing[0])+1));
assert.deepEqual(nextWorker.input.slice(0,end),nextRound.input.slice(0,end));
assert.equal(nextWorker.input[end-1].content[0].text,revised);
assert.equal(nextWorker.input.slice(end).filter(m=>m.role==='user').length,2);
assert.equal(json(nextWorker).split('Signed sample result.').length,17);
assert.doesNotMatch(json(nextWorker),/PRIVATE_WAKE|receipt verified|Reviewed the sample\./);
assert.ok(jobs.at(-1).store.read('affinity').match);
console.log('Combined findings reached the lookup limit. Pending review held the parent stable until the next genuine owner after acceptance.');

// Simulate the guard's stdout and the T3 forge, never provider or GitHub
// access. Real SDK, publication handlers, signed workers, checks and journal.
loadExtension=true;
const repository='hypermemetic-ai/qq-workflows', number=532, base='main', topic='t3/fixture';
const head='a'.repeat(40), changedHead='b'.repeat(40), pr={host:'github.com',repository,number,url:`https://github.com/${repository}/pull/${number}`};
const create=()=>call(bridge+'pull_request_create',{base,title:'Fix',body:'Tested.'});
const merge=(args={})=>call(bridge+'pull_request_merge',{number,expectedHeadSha:head,...args});
const commit=()=>call('git',{action:'commit',subject:'Fix'});
const target={...pr,state:'open',isDraft:false,headSha:head,headBranch:topic,baseBranch:base};
const clean=`# branch.oid ${head}\0# branch.head ${topic}\0# branch.upstream origin/main\0# branch.ab +1 -0\0`;
const original=childProcess.spawn, published=[];
let status=clean, remote=target, commits=0, creates=0, reads=0, duringRead;
childProcess.spawn=(file,args,options)=>{
  assert.equal(file,'/usr/bin/setpriv');assert.equal(options.env.SLOT_LANE,'light');
  const proc=Object.assign(new EventEmitter(),{stdin:new PassThrough(),stdout:new PassThrough(),stderr:new PassThrough()});
  const check=args.includes('status');
  if(check)assert.deepEqual(args.slice(args.indexOf('git')),['git','--no-optional-locks','--no-replace-objects','-c','core.fsmonitor=false',
    'status','--porcelain=v2','--branch','--untracked-files=normal','--ignore-submodules=none','-z']);
  else {assert.ok(args.includes('commit'));commits++;}
  queueMicrotask(()=>{
    proc.stdout.end(check?status:`[${topic} abc] Fix\n${head} Fix\n`);proc.stderr.end();proc.emit('close',0,null);
  });
  return proc;
};
syncBuiltinESMExports();
globalThis.forge=(name,args)=>{
  if(name==='pull_request_create'){creates++;return {...pr,headBranch:topic,created:true};}
  if(name==='pull_request_read'){
    assert.deepEqual(args,{repository,number});reads++;duringRead?.();return remote;
  }
  assert.equal(name,'pull_request_merge');published.push(args);return {...pr,state:'merged'};
};
async function approved(...scope){
  parent.dispose();
  for(const name of ['threads','provider_threads','runs','messages','subagents'])db.exec(`DELETE FROM ${table+name}`);
  lead=SessionManager.create(root,home+'/sessions');bind(actor,lead);lead.appendMessage({role:'user',content:long,timestamp:1});parent=await open(lead);
  await ask('Fix this problem.',dispatch('Ordinary'),text('Pending.'));
  const writer=jobs.at(-1), count=creates;
  await accept([writer],run,[commit(),create(),...scope.map(constraints=>dispatch(constraints))]);
  assert.equal(creates,count+1);assert.equal(commits,creates);
  return {writer,reviewers:jobs.slice(-scope.length),origin:run};
}
{
  const {reviewers,origin}=await approved('read-only');
  const before=creates;
  await accept(reviewers,origin,[dispatch('review')]);
  assert.notEqual(jobs.at(-1),reviewers[0]);
  parent.dispose();lead=SessionManager.open(lead.getSessionFile());parent=await open(lead);
  await accept([jobs.at(-1)],run,[merge(),commit(),create()]);
  assert.equal(commits,before,'no commit from readers');assert.equal(creates,before,'no create from readers');
  assert.equal(published.length,1,'the unchanged approved PR must merge after a separate read-only review');
  assert.deepEqual(published[0],{number,repository,expectedHeadSha:head});assert.equal(reads,2);
}
// Each negative case gets fresh authority: a rejected merge cannot itself
// be the reason subsequent attempts are held.
for(const [kind,change] of [
  ['other PR',{args:{number:number+1}}],['other repository',{args:{repository:'foreign/name'}}],
  ['other environment',{args:{environmentId:'other'}}],['other head',{args:{expectedHeadSha:changedHead}}],
  ['extra target',{args:{url:'https://elsewhere/pull/17'}}],['unspecified PR',{args:{number:undefined}}],
  ['auto-merge',{args:{auto:true}}],['stack',{args:{stack:true}}],
  ['retargeted',{pr:{baseBranch:'trunk'}}],['replaced PR',{pr:{number:number+1}}],
  ['moved repository',{pr:{repository:'foreign/name'}}],['moved host',{pr:{host:'elsewhere'}}],
  ['draft',{pr:{isDraft:true}}],['closed',{pr:{state:'closed'}}],
  ['moved remote head',{pr:{headSha:changedHead}}],['moved remote branch',{pr:{headBranch:'other'}}],
  ['dirty tree',{local:clean+'? untracked.txt\0'}],['dirty index',{local:clean+'1 M. changed.txt\0'}],
  ['moved branch',{local:clean.replace(topic,'another')}],['moved HEAD',{local:clean.replace(head,changedHead)}],
  ['revoked writer',{pre:({writer})=>writer.store.revoke()}],
  ['revoked review',{pre:({reviewers})=>reviewers[0].store.revoke()}],
  ['stale review',{pre:({reviewers})=>reviewers[0].store.save('steer-1',{revision:1})}],
  ['failed review',{pre:({reviewers})=>db.prepare(`UPDATE ${table}runs SET status='failed' WHERE thread_id=?`).run(reviewers[0].id)}],
  ['edited journal',{pre:({writer})=>lead.appendContextEdit(writer.store.read('grant').callEntry,{content:'edited'})}],
  ['late revocation',{during:({writer})=>writer.store.revoke()}],
  ['withdrawn permissions',{during:()=>register(randomUUID())}],
  ['late queue',{during:()=>add('runs',actor,randomUUID(),actor,'queued',4,instance,{})}],
  ['tampered approval',{pre:({writer})=>{
    const created=lead.getBranch().find(e=>e.message?.toolName===bridge+'pull_request_create');
    writeFileSync(writer.store.dir+'/merge-'+hash(created.message.toolCallId),'forged');
  }}],
  ['cancelled',{cancel:true}],['failed control',{failed:true}],['review with errors',{error:true}],['new writer',{scope:'Ordinary'}],
  ['shell investigation',{scope:'investigate'}],['pending sibling',{pending:true}],
]){
  const state=await approved(change.scope??'review',...(change.pending?['read-only']:[]));
  const n=reads;
  state.reviewers[0].error=change.error;
  const actions=change.failed?[call('manage_execution',{action:'accept',request:state.writer.store.id,instruction:'stale'})]:[];
  await accept(state.reviewers.slice(0,1),state.origin,[...actions,()=>{
    remote={...target,...change.pr};status=change.local??clean;change.pre?.(state);
    duringRead=()=>change.during?.(state);
    return merge(change.args);
  }],change.cancel);
  const result=lead.getBranch().findLast(e=>e.message?.toolName===bridge+'pull_request_merge');
  assert.equal(result?.message.isError,true,kind);assert.equal(published.length,1,kind);
  if(change.pr||change.local||change.during)assert.equal(reads,n+1,kind);
  register(actor);remote=target;status=clean;duringRead=undefined;
}
{
  const {reviewers,origin}=await approved('review');
  await accept(reviewers,origin);
  await ask('Do not merge.',merge(),text('Held.'));
  assert.equal(published.length,1,'owner superseded the approval');
}
console.log('Workflows: signed writer merge preserved through reopen and two sequential reviews; changed release, input, permissions, controls and stale evidence rejected.');
childProcess.spawn=original;syncBuiltinESMExports();delete globalThis.forge;
parent.dispose();db.close();

// Conflict between the verified fork and either Pi's request or final
// headers must never silently reroute an inference. No HTTP sent here.
const before=fetches;
const session=jobs[0].manager.getSessionId(),parentId=lead.getSessionId();
env.T3CODE_THREAD_ID=jobs[0].id;env.QQ_PI_REQUEST=jobs[0].store.id;
for(const [extra,headers,patch] of [
  [{previous_response_id:'old'}],[{conversation:'parent'}],[{store:true}],
  [{client_metadata:{session_id:parentId}}],[{prompt_cache_key:parentId}],
  [{},{'session_id':parentId}],[{},{'thread-id':parentId}],[{},{'x-codex-turn-state':'old'}],
  [{},{'conversation-id':parentId}],[{},{'x-codex-parent-thread-id':parentId}],
  [{},{'x-codex-turn-metadata':'old'}],[{},{},{session:parentId}],
  [{},{},{request:randomUUID()}],[{},{},{parent:session}],[{},{},{parent:'invalid'}],
]){
  const result=await adapter.streamSimple(runtime.getModel(provider,id),{messages:[{role:'user',content:'Fixture',timestamp:0}]},{
    sessionId:session,headers,onPayload:p=>({...p,...extra,input:Object.defineProperty(p.input,Symbol.for('qq.pi.codex.fork'),
      {value:{request:env.QQ_PI_REQUEST,session,parent:parentId,...patch}})}),
  }).result();
  assert.equal(result.stopReason,'error');assert.match(result.errorMessage,/Codex fork identity mismatch/);
  assert.equal(fetches,before);
}
const stop=new AbortController();
const cancelled=await adapter.streamSimple(runtime.getModel(provider,id),{messages:[{role:'user',content:'Fixture',timestamp:0}]},{
  sessionId:session,signal:stop.signal,onPayload:p=>{
    Object.defineProperty(p.input,Symbol.for('qq.pi.codex.fork'),{value:{request:env.QQ_PI_REQUEST,session,parent:parentId}});
    stop.abort();return p;
  },
}).result();
assert.equal(cancelled.stopReason,'aborted');assert.equal(fetches,before);
console.log('Codex fork affinity: distinct thread/request IDs, Fast + Standard, 401, raw counters, cancellation and conflicting identity checks passed.');
