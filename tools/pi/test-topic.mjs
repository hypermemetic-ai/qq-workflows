// test-worktree.py supplies a synthetic, active shared seat, a local-only
// Git transport and a stub bridge. No model, server or credentials.
import assert from 'node:assert/strict';
import childProcess from 'node:child_process';
import {syncBuiltinESMExports} from 'node:module';
import {EventEmitter} from 'node:events';
import {PassThrough} from 'node:stream';
import {randomUUID} from 'node:crypto';
import {readSync,writeSync,readFileSync,writeFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {SessionManager,createReadTool} from '@earendil-works/pi-coding-agent';
import {profileDir} from './execution.ts';
import {topicRepository as repository,hash,Handoff,instance,model,projectIndex} from './handoff.ts';
import primary from './t3-controls.ts';

for (const permission of ['net','child','addons']) assert.equal(process.permission.has(permission),false);
const env=process.env,actor=env.T3CODE_THREAD_ID,project=env.QQ_PI_PROJECT_ID,cwd=process.cwd();
assert.equal(repository,'hypermemetic-ai/logic');
// Give the same control code local Git results and a simulated job pipe,
// not an SDK capable of running arbitrary commands.
process.stdin._handle.setBlocking(true);
function host(request){
  writeSync(1,JSON.stringify(request)+'\n');
  const data=Buffer.alloc(65536);
  let end=0;
  do {assert.equal(readSync(0,data,end,1),1);} while(data[end++]!==10);
  return JSON.parse(data.subarray(0,end).toString());
}
childProcess.execFileSync=(name,args)=>{
  assert.equal(name,'git');
  const [code,out,err]=host({git:args});assert.equal(code,0,err);return Buffer.from(out);
};
childProcess.spawn=(name,args,{cwd:dir,env:job})=>{
  assert.equal(name,'/usr/bin/setpriv');assert.equal(dir,cwd);
  assert.deepEqual(args.slice(-4),['--','python3','-IB',env.HOME+'/projects/qq-workflows/tools/pi/project-control.py']);
  const child=Object.assign(new EventEmitter(),{stdin:new PassThrough(),stdout:new PassThrough(),stderr:new PassThrough()});
  child.stdin.once('finish',()=>{
    const [code,out,err]=host({input:child.stdin.read().toString(),session:job.QQ_PI_SESSION_FILE});
    child.stdout.end(out);child.stderr.end(err);child.emit('close',code,null);
  });
  return child;
};
syncBuiltinESMExports();
const git=(...args)=>childProcess.execFileSync('git',args).toString().trim();
const remote=(...args)=>git('-C',env.HOME+'/upstream.git',...args);
const guidance=env.QQ_PI_SEAT,profile=env.QQ_PI_CONTROLS,mode=process.argv[2],initial=git('status','--short');
let base=git('rev-parse','HEAD'), value='Verified\n';
const db=new DatabaseSync(env.HOME+'/.t3/userdata/statev2.sqlite'),table='orchestration_v2_projection_',json=JSON.stringify;
const insert=(name,...v)=>db.prepare(`INSERT INTO ${table+name} VALUES(${v.map(()=>'?')})`).run(...v.map(x=>x&&typeof x==='object'?json(x):x));
const session=id=>SessionManager.create(cwd,profileDir+'/sessions/'+hash(id));
let lead=session(actor);
const signal=new AbortController().signal;
const append=message=>lead.appendMessage({timestamp:Date.now(),...message});
db.prepare(`UPDATE ${table}provider_threads SET payload_json=? WHERE provider_thread_id='new'`)
  .run(json({nativeThreadRef:{driver:'pi',strength:'strong',nativeId:lead.getSessionFile()}}));
insert('run_attempts',actor,'run','new',instance,'running','attempt',{nativeThreadId:lead.getSessionFile()});
const ctx={sessionManager:lead,mode:'rpc',cwd,thinkingLevel:'xhigh',signal,hasPendingMessages:()=>false,
  model:{provider:'openai-codex',id:'gpt-6.3-astra',api:'openai-codex-responses'}};
const selection={instanceId:instance,model,options:[{id:'thinking',value:'xhigh'}]};
const checked='pull_request_merge_checked_v1',prefix='mcp__t3-code__',create=prefix+'pull_request_create',read=prefix+'pull_request_read',merge=prefix+'pull_request_merge';
let number=34;
const identity=()=>({repository,host:'github.com',number,url:`https://github.com/${repository}/pull/${number}`});
const outcome=(text,details={})=>({content:[{type:'text',text:json(text)}],details});
let head,topic,job,creates=0,merges=0,override={},support=mode!=='host';
globalThis.forge=api=>{
  const catalogue=['pull_request_create','pull_request_read','pull_request_list','pull_request_merge',
    'watch_pull_request','unwatch_pull_request','ci_logs','ci_rerun','request_secret'];
  if(support){
    if(mode==='review')catalogue.unshift(checked);
    else catalogue.push(checked);
  }
  const required=['repository','number','expectedHeadSha','expectedBaseBranch','expectedHeadBranch'];
  const properties=Object.fromEntries(required.map(k=>[k,{type:k==='number'?'integer':'string'}]));
  if(support==='malformed')delete properties.expectedBaseBranch;
  for(const name of catalogue) api.registerTool({name:prefix+name,parameters:name===checked?{required,properties}:{},execute:async(_,args)=>{
    const details={server:'t3-code',tool:name};
    const pr={...identity(),headBranch:topic,baseBranch:'main',isDraft:false,state:'open'};
    if(name==='pull_request_create'){
      assert.deepEqual(args,{head:topic,base:'main',title:'Fix',body:'Checked.'});
      assert.equal(remote('rev-parse',topic),head);assert.equal(git('rev-parse','@{u}'),head);
      const created=mode!=='lost' || creates===0;
      creates++;return outcome({...identity(),headBranch:topic,created},details);
    }
    if(name==='pull_request_read'){
      assert.deepEqual(args,{repository,number});
      return outcome({...pr,headSha:head,mergeability:'mergeable',behindBy:0,autoMergeEnabled:false,
        unresolvedThreads:0,checks:{passed:2,pending:0,failed:[]},...override},details);
    }
    assert.notEqual(name,'pull_request_list','a cached listing cannot authorize a merge');
    if(name==='watch_pull_request' || name==='unwatch_pull_request'){
      assert.deepEqual(args,{repository,number});
      return outcome({...identity(),watching:name==='watch_pull_request'},details);
    }
    assert.equal(name,checked,'never call the SHA-only action');
    assert.deepEqual(args,{repository,number,expectedHeadSha:head,expectedBaseBranch:'main',expectedHeadBranch:topic});
    merges++;
    if(mode==='lost') throw Error('Lost response');
    remote('update-ref','refs/heads/main',head,base);return outcome({...identity(),state:'merged'},details);
  }});
};
async function register(){
  const tools={},hooks={},before=[],inputs=[],api={registerTool:t=>tools[t.name]=t,on:(k,h)=>{
    if(k==="before_agent_start" && !env.QQ_PI_REQUEST)before.push(h);
    if(k==="input" && !env.QQ_PI_REQUEST)inputs.push(h);
    if(env.QQ_PI_REQUEST || !hooks[k])hooks[k]=h;},
    appendEntry:(k,v)=>lead.appendCustomEntry(k,v),setActiveTools:n=>api.active=n.filter(name=>name in tools),getActiveTools:()=>api.active};
  await primary(api);
  if(inputs.length)hooks.input=(...args)=>inputs.forEach(h=>h(...args));
  if(before.length)hooks.before_agent_start=(event,ctx)=>{
    event.systemPromptOptions={skills:[],sections:{}};
    for(const hook of before) {
      const result=hook(event,ctx);
      if(result?.systemPrompt)event.systemPrompt=result.systemPrompt;
    }
    assert.match(event.systemPrompt,/For PR delivery/);
    assert.doesNotMatch(event.systemPrompt,/For direct main delivery/);
  };
  assert.ok(!tools[prefix+checked]);
  return {api,tools,hooks};
}
let {tools,hooks,api}=await register();
hooks.session_start({},ctx);
async function reopen(){
  env.QQ_PI_SEAT=guidance;env.QQ_PI_CONTROLS=profile;lead=SessionManager.open(lead.getSessionFile());ctx.sessionManager=lead;
  ({tools,hooks,api}=await register());hooks.session_start({},ctx);
}
append({role:'user',content:'Deliver the checked change.'});
append({role:'assistant',content:[{type:'text',text:'Checking.'}]});

assert.deepEqual(tools.git.parameters.properties.action.enum,['status','cached','commit']);
assert.ok(!tools.review && tools[read] && !tools[prefix+'request_secret'] && !tools.work_history && !tools[prefix+'ci_rerun']);
hooks.before_agent_start({systemPrompt:'Synthetic'},ctx);
async function run(id,name,args,parent){
  const reason=hooks.tool_call({toolName:name,parentToolCallId:parent,input:args},ctx);
  assert.equal(reason,undefined);return tools[name].execute(id,args,signal,undefined,ctx);
}
let active;
async function call(name,args){
  const id=active=randomUUID();
  append({role:'assistant',content:[{type:'toolCall',name,id,arguments:args}]});
  let result;
  try { result=await run(id,name,args); }
  catch(error){result={content:[{type:'text',text:error.message}],details:{},isError:true};}
  append({role:'toolResult',toolName:name,toolCallId:id,isError:false,...result});
  hooks.turn_end();
  if(result.isError)throw Error(result.content[0].text);
  return result;
}
async function denied(name,args,pattern){
  const leaf=lead.getLeafId(),n=merges;
  await assert.rejects(call(name,args),pattern);assert.equal(merges,n);lead.branch(leaf);hooks.turn_end();
}
ctx.executeTool=async(name,args)=>{
  const response=value=>({result:outcome(value)});
  if(name===prefix+'orchestrator_capabilities')return response({parentThreadId:actor,inheritedProviderInstanceId:instance,
    inheritedModel:model,runtimeMode:'full-access',features:{cancellation:true,appOwnedSubagents:true},
    providers:[{providerInstanceId:instance,driverKind:'pi',canRunChildTask:true,models:[{id:model,options:[{id:'thinking',values:['xhigh']}]}]}]});
  if(name!==prefix+'delegate_task')return {result:await run(randomUUID(),name,args,active)};
  const id=randomUUID(),child=session(id),taskId='delegated-task:'+encodeURIComponent(':delegate-task:'+args.clientRequestId);
  insert('threads',id,project,instance,'full-access',null,null,id,{id,projectId:project,activeProviderThreadId:id,
    modelSelection:selection,lineage:{relationshipToParent:'subagent',parentThreadId:actor},forkedFrom:{nodeId:taskId}});
  insert('provider_threads',id,id,'pi',null,instance,{nativeThreadRef:{driver:'pi',strength:'strong',nativeId:child.getSessionFile()}});
  insert('runs',id,id,id,instance,'running',1,{userMessageId:'opening'});
  insert('messages',id,id,'user','opening',{createdBy:'agent',creationSource:'mcp',senderThreadId:actor,text:args.task});
  insert('subagents',actor,id,'run',taskId,instance,'app_owned','pi',{id:taskId,threadId:actor,providerInstanceId:instance,
    title:args.title,prompt:args.task,model,modelSelection:selection,driver:'pi',origin:'app_owned',createdBy:'agent',parentNodeId:'root',
    runId:'run',status:'running',childThreadId:id,completionWake:'always'});
  const notice='Delegated task node:'+taskId;
  insert('messages',actor,'run','user',randomUUID(),{creationSource:'server',text:notice,delegatedCompletion:{parentRunId:'run',taskIds:[taskId]}});
  job={id,child,notice};return response({taskId,childNodeId:taskId,childThreadId:id,model,providerInstanceId:instance,options:selection.options});
};
async function work(review=false){
  const {details:grant}=await call('execute',{task:'Check the change',...(review?{constraints:'review'}:{})});
  const {id,child,notice}=job,request=grant.request,store=new Handoff(request);
  const snapshot=store.read('snapshot');assert.equal(!!snapshot.cleanBase,!review);
  Object.assign(env,{QQ_PI_REQUEST:request,T3CODE_THREAD_ID:id,QQ_PI_SEAT:'Shared'});delete env.QQ_PI_REVIEW;delete env.QQ_PI_PR;
  const worker=await register(),context={...ctx,sessionManager:child};
  assert.ok(!worker.tools.git && !worker.tools.review && !worker.tools[create] && !worker.tools[merge]);
  assert.match(worker.hooks.input({source:'rpc',text:'Task\n\n'+grant.prompt},context).text,/Check the change/);
  if(!review){
    writeFileSync('change',value);git('add','--','change','untracked');
    assert.equal(projectIndex(snapshot.cleanBase),undefined,'pre-existing untracked work must not be staged');
    git('restore','--staged','--','untracked');
  }
  const check={toolName:'read',input:{path:'change'}};
  assert.equal(worker.hooks.tool_call(check,context),undefined);
  const actual=await createReadTool(cwd).execute('check',check.input);
  assert.equal(actual.content[0].text,value);
  worker.hooks.message_end({message:{role:'toolResult',toolName:'read',toolCallId:'check',...actual,isError:false,timestamp:1}},context);
  worker.hooks.message_end({message:{role:'assistant',content:[{type:'text',text:'Checked.'}],stopReason:'stop',timestamp:2}},context);
  const {receipt}=store.read('result-0');assert.equal(!!receipt.staged,!review);
  db.exec(`UPDATE ${table}runs SET payload_json=json_set(payload_json,'$.delegatedCompletion.disposition','open') WHERE run_id='run';
    UPDATE ${table}runs SET status='completed' WHERE run_id='${id}'; UPDATE ${table}subagents SET payload_json=json_set(payload_json,'$.status','completed');`);
  delete env.QQ_PI_REQUEST;Object.assign(env,{T3CODE_THREAD_ID:actor,QQ_PI_REVIEW:'1',QQ_PI_PR:repository});
  const delivery=hooks.message_end({message:{role:'user',content:notice,timestamp:3}},ctx).message;
  assert.equal(delivery.qqDelivery.digest,receipt.digest);append(delivery);
  return {request,action:'accept',instruction:'Checked the change.'};
}
const commit={action:'commit',subject:'Fix',paths:['change']},open={title:'Fix',body:'Checked.'};
const writer=await work();
await denied('git',commit,/outstanding/);await denied(create,open,/outstanding/);
await call('manage_execution',writer);
await denied('git',{action:'push',commit:base});
await denied('git',{...commit,paths:['change','untracked']},/accepted paths/);
writeFileSync('change','New edit');await denied('git',commit,/staged work changed/);git('add','change');
await denied('git',commit,/staged work changed/);writeFileSync('change','Verified\n');git('add','change');
git('config','remote.origin.gh-resolved','other/name');await denied('git',commit,/destination changed/);
git('config','--unset','remote.origin.gh-resolved');
git('remote','set-url','--push','origin','https://github.com/other/name');await denied('git',commit,/destination changed/);
git('config','--unset','remote.origin.pushurl');
git('switch','-qc','other');await denied('git',commit,/destination changed/);git('switch','-q','main');
assert.equal(git('rev-parse','HEAD'),base);
await call('git',commit);head=git('rev-parse','HEAD');topic=git('branch','--show-current');
assert.equal(topic,'t3/pi-'+writer.request);assert.equal(git('rev-parse','main'),base);
assert.equal(git('diff','--name-only',base,head),'change');
await denied(create,{...open,head:'main'});await denied(create,{...open,base:'other'});await denied(create,{...open,environmentId:'other'});
assert.equal(remote('branch','--format=%(refname:short)'),'main');
const stale=db.prepare(`UPDATE ${table}threads SET project_id=? WHERE thread_id=?`);
stale.run('other',actor);await denied(create,open);stale.run(project,actor);
const committed=lead.getLeafId();
lead.branch(lead.getBranch().at(-2).id);await denied(create,open,/Reconcile the local commit/);lead.branch(committed);
append({role:'user',content:'Wait before opening.'});await denied(create,open);lead.branch(committed);
git('config','remote.pushDefault','other');await denied(create,open,/destination changed/);git('config','--unset','remote.pushDefault');
git('switch','-q','main');await denied(create,open);git('switch','-q',topic);
assert.equal(remote('branch','--format=%(refname:short)'),'main');
api.active=api.active.filter(n=>n!==merge);await denied(create,open,/tools unavailable/);api.active.push(merge);
await call(create,open);assert.equal(creates,1);
const land={number,expectedHeadSha:head};
await denied(merge,land,/Read the current PR/);
await denied(read,{number,repository:'elsewhere/logic'});
await call(read,{number});
if(mode==='host'){
  // Neither a green cached read nor a malformed capability can reserve a submission.
  for(const next of ['malformed',true]){
    await assert.rejects(call(merge,land),/checked merge v1 unavailable/);
    assert.equal(merges,0);assert.equal(remote('rev-parse','main'),base);
    assert.equal(typeof lead.getBranch().at(-1).message.details.waitingForHost,'string');
    support=next;await reopen();
    await denied(merge,land,/Read the current PR/);
    await call(read,{number});
  }
  await call(merge,land);
  assert.equal(merges,1);assert.equal(remote('rev-parse','main'),head);
  console.error('Missing checked merge v1: no reservation. Upgrade + reread allowed one signed submission.');
  db.close();process.exit(0);
}
if(mode==='lost'){
  await assert.rejects(call(merge,land),/Lost response/);
  const failed=lead.getBranch().at(-1);
  assert.ok(failed.message.isError);assert.equal(merges,1);
  for(const crash of [false,true]){
    // Keep the real error first. Also resume at the submitted tool call as
    // if the process died before recording any result.
    if(crash)lead.branch(failed.parentId);
    await call(read,{number});await reopen();
    assert.equal(lead.getBranch().some(e=>e.id===failed.id),!crash);
    await denied(merge,land);
    const existing=await call(create,open);
    assert.deepEqual(JSON.parse(existing.content[0].text),{...identity(),headBranch:topic,created:false});
    await call(read,{number});await assert.rejects(call(merge,land),/Merge previously reserved/);
    assert.equal(merges,1);
  }
  console.error('Lost response and missing result: reopening the existing PR never resubmitted the merge.');
  db.close();process.exit(0);
}
if(mode==='ordinary'){
  await call(merge,land);
  assert.equal(merges,1);assert.equal(remote('rev-parse','main'),head);
  assert.equal(git('status','--short'),initial);
  remote('update-ref','-d','refs/heads/'+topic,head);
  assert.equal(git('ls-remote','--refs','origin','refs/heads/'+topic),'');
  git('fetch','--no-tags','--no-recurse-submodules','origin','refs/heads/main:refs/remotes/origin/main');
  git('diff','--quiet','HEAD','origin/main');git('switch','--no-overwrite-ignore','main');
  git('merge','--ff-only','--no-overwrite-ignore','origin/main');
  assert.equal(git('rev-parse','--abbrev-ref','@{u}'),'origin/main');
  assert.equal(git('rev-parse','HEAD'),git('rev-parse','origin/main'));
  assert.equal(git('status','--short'),initial);
  base=head;number++;value='Second change\n';
  append({role:'user',content:'Deliver a second change.'});
  const second=await work();await call('manage_execution',second);
  await call('git',commit);head=git('rev-parse','HEAD');topic=git('branch','--show-current');
  assert.equal(topic,'t3/pi-'+second.request);assert.notEqual(head,base);
  await call(create,open);await call(read,{number});await call(merge,{number,expectedHeadSha:head});
  assert.equal(merges,2);assert.equal(creates,2);assert.equal(remote('rev-parse','main'),head);
  assert.equal(readFileSync('untracked','utf8'),'Not part of this change');
  console.error('Simulated forge: two reviewed deliveries after remote topic deletion; unrelated file intact.');
  db.close();process.exit(0);
}
const review=await work(true);
await denied(merge,land);const waiting=lead.getLeafId();
await call('manage_execution',{action:'cancel',request:review.request});await denied(merge,land);
lead.branch(waiting); // cancellation also revoked the store. Use a fresh review, not a resurrected grant.
assert.throws(()=>new Handoff(review.request).current());
lead.branch(lead.getBranch().findLast(e=>e.message?.toolName===read).id);
await call('manage_execution',await work(true));
await denied('git',commit);await denied(create,open);
for(const args of [{expectedHeadSha:base},{stack:true},{auto:true},{repository:'other/project'},{number:35}])await denied(merge,{...land,...args});
for(override of [{baseBranch:'other'},{headBranch:'other'},{headSha:base},{repository:'other/logic'},{state:'closed'},
  {checks:{pending:2,failed:[]}}, {isDraft:true}])await denied(merge,land);
override={};
for(const key of ['expectedHeadBranch','expectedBaseBranch'])await denied(merge,{...land,[key]:'other'});
const saved=lead.getLeafId();append({role:'user',content:'Hold this change.'});await denied(merge,land);lead.branch(saved);
writeFileSync('change','Changed again');await denied(merge,land);writeFileSync('change','Verified\n');
remote('update-ref','refs/heads/main',head,base);await denied(merge,land);remote('update-ref','refs/heads/main',base,head);
remote('update-ref','refs/heads/'+topic,base,head);await denied(merge,land);remote('update-ref','refs/heads/'+topic,head,base);
git('commit','-q','--allow-empty','-m','Intervening');await denied(merge,land);git('update-ref','HEAD',head,git('rev-parse','HEAD'));
assert.equal(remote('rev-parse','main'),base);
// Keep this real preflight error in the journal. It must not be mistaken
// for a sent merge, or allow a retry without a new matching read.
override={checks:{pending:1,failed:[]}};
await assert.rejects(call(merge,land),/pending; merge not sent/);assert.equal(merges,0);
const held=lead.getBranch().at(-1);assert.ok(held.message.isError);override={};
assert.equal(typeof held.message.details.waitingForChecks,'string');
await denied(merge,land,/Read the current PR/);
append({role:'user',content:'Pause the delivery.'});await call(read,{number});await denied(merge,land);
lead.branch(held.id);
append({...held.message,details:{waitingForChecks:'forged'}});await call(read,{number});await denied(merge,land);
lead.branch(held.id);
await call(prefix+'watch_pull_request',{number});
// T3 606a112d63 dispatchPullRequestWatchSync: only the exact server
// monitor stamp preserves this approved merge, and never grants new work.
db.exec(`ALTER TABLE ${table}messages ADD COLUMN node_id`);
const wake=(sha)=>{
  const source={kind:'monitor',pullRequest:{host:'github.com',repository,number,headSha:sha}};
  db.prepare(`UPDATE ${table}runs SET payload_json=json_set(payload_json,'$.userMessageId',?) WHERE run_id='run'`).run(sha);
  db.prepare(`INSERT INTO ${table}messages VALUES (?,?,?,?,?,?)`)
    .run(actor,'run','user',sha,json({createdBy:'agent',creationSource:'server',notification:{source}}),'root');
  hooks.input({source:'rpc',text:'Status'},ctx);
  const message=hooks.message_end({message:{role:'user',content:'Status',timestamp:1}},ctx).message;
  assert.ok(message.qqOwnerHold);assert.equal(message.qqWatch,`${number}:${sha}`);append(message);
};
const watching=lead.getLeafId();wake(base);await call(read,{number});await denied(merge,land);
lead.branch(watching);db.exec(`DELETE FROM ${table}messages WHERE node_id='root'`);
wake(head);await denied(create,open);await denied(merge,land,/Read the current PR/);
await call(read,{number});lead=SessionManager.open(lead.getSessionFile());ctx.sessionManager=lead;
assert.ok(lead.getBranch().some(e=>e.id===held.id && e.message?.isError));
for(override of [{headSha:base},{baseBranch:'other'},{headBranch:'other'}])await denied(merge,land);
override={};
await call(merge,land);assert.equal(merges,1);assert.equal(creates,1);
await call(prefix+'unwatch_pull_request',{number});
assert.equal(remote('rev-parse','main'),head);assert.equal(git('status','--short'),initial);
assert.equal(readFileSync('untracked','utf8'),'Not part of this change');
console.error('Simulated forge: signed pending hold kept through watch wake, read and reopen; one merge. Direct main, unreviewed/cancelled work, stale owner, project, branch, files, remotes, PR and checks refused.');
db.close();
