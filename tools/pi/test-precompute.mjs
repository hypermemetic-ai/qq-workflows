import assert from "node:assert/strict";
import { copyFileSync, chmodSync, mkdirSync, readFileSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import { zstdDecompressSync } from "node:zlib";
import { createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager, VERSION } from "@earendil-works/pi-coding-agent";
import { createAssistantMessageEventStream } from "@earendil-works/pi-ai";
import { forecast, pilotDirectory } from "./precompute.ts";
import { project } from "./execution.ts";

assert.equal(process.cwd(), process.env.HOME);
for (const permission of ["net", "child", "addons"]) assert.equal(process.permission.has(permission), false);
assert.equal(VERSION, "1.10.0");
assert.equal(pilotDirectory(), undefined);
const growth = [[0,116500,1],[40,117000,1],[80,117500,1]];
const settings = {enabled:true, reserveTokens:10000, keepRecentTokens:2000};
const cuts = [39,40,41].map(nativeMs => ({window:128000,reserve:10000,keep:2000,nativeMs}));
assert.ok(forecast(cuts,growth,128000,settings));
assert.ok(!forecast(cuts.slice(1),growth,128000,settings));
assert.ok(!forecast(cuts,growth.slice(1),128000,settings));
assert.ok(!forecast(cuts,growth,128000,{...settings,keepRecentTokens:400}));
assert.ok(!forecast(cuts,growth,128000,{...settings,reserveTokens:9000}));

const provider = "openai-codex", modelId = "gpt-6.3-astra", baseUrl = "https://chatgpt.com/backend-api";
const cost = {input:0,output:0,cacheRead:0,cacheWrite:0,total:0};
const usage = input => ({input,output:1,cacheRead:0,cacheWrite:0,totalTokens:input+1,cost});
const text = text => ({type:"text",text});
const tool = (name,id,args={}) => ({type:"toolCall",name,id,arguments:args});
const assistant = (content,input=100) => ({role:"assistant",api:"openai-codex-responses",model:modelId,provider,
  content,usage:usage(input),timestamp:Date.now(),stopReason:content[0]?.type === "toolCall" ? "toolUse" : "stop"});
const user = content => ({role:"user",content,timestamp:1});
function seed(manager,second,recover) {
  const later = s => recover ? {...user(s),qqDelivery:{}} : user(s);
  const id = manager.appendMessage(user(second ? "Next decision" : "Preserve blue"));
  for (const [name,path] of second ? [["read","b"],["write","c"]] : [["read","a"],["edit","b"]]) {
    manager.appendMessage(assistant([tool(name,`seed-${name}-${path}`,{path})]));
    manager.appendMessage({role:"toolResult",toolName:name,toolCallId:`seed-${name}-${path}`,content:[text("OK")],isError:false,timestamp:1});
  }
  for (let i=0;i<10;i++) {
    manager.appendMessage(later(i + " "+ "history ".repeat(300)));
    manager.appendMessage(assistant([text("noted")]));
  }
  manager.appendMessage(later("Correction: use green"));
  return id;
}

// Load the actual extension through Pi's loader. Replace only the credential
// socket and use the observer controlled by the disposable session below.
const adapter = readFileSync("codex-route.ts","utf8")
  .replace(/function lookup\([\s\S]*?\n}/, "const lookup = (...args) => globalThis.fixtureLookup(...args);")
  .replace("const observe = dir ? precompute(pi, dir) : undefined;", "globalThis.recordPilot = precompute; const observe = signal => globalThis.fixtureObserve(signal);");
writeFileSync("probe.ts",adapter);
async function loadRouter(file) {
  const loader = new DefaultResourceLoader({cwd:process.cwd(),agentDir:process.env.PI_CODING_AGENT_DIR,
    noExtensions:true,noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true,
    additionalExtensionPaths:[`${process.cwd()}/${file}`]});
  await loader.reload();
  const extensions = loader.getExtensions();
  assert.deepEqual(extensions.errors,[]);
  return extensions;
}
const extensions = await loadRouter("probe.ts");
const adapterProvider = extensions.runtime.pendingNativeProviderRegistrations.find(r=>r.provider.id===provider).provider;
const lookups = [], requests = [];
let status = 200;
globalThis.fixtureLookup = async (mode,signal,rejected) => {
  lookups.push(mode);
  const claims = {"https://api.openai.com/auth":{chatgpt_account_id:"synthetic"}};
  return {token:`a.${Buffer.from(JSON.stringify(claims)).toString("base64url")}.${rejected ? "c" : "b"}`,account:"synthetic"};
};
globalThis.fetch = async (url,init) => {
  const body = typeof init.body === "string" ? init.body : zstdDecompressSync(init.body).toString();
  requests.push({url,body,headers:Object.fromEntries(init.headers)});
  const code = status;
  status = 200;
  return new Response('data: {"type":"response.completed","response":{"id":"resp_test","status":"completed","output":[]}}\n\n',
    {status:code,headers:{"content-type":"text/event-stream"}});
};
const catalog = await ModelRuntime.create({modelsPath:null,refreshOnCreate:false});
const model = catalog.getModel(provider, modelId), peek = new AbortController(), wrapped = "qq-no-refresh:"+baseUrl;
globalThis.fixtureObserve = signal => signal === peek.signal ? {peek:true} : undefined;
process.env.QQ_PI_PROJECT_ID = "synthetic";
const send = (baseUrl, signal) => adapterProvider.streamSimple({...model,baseUrl}, {messages:[user("fixture")]},
  {signal, onPayload:signal ? undefined : payload=>({...payload,service_tier:"priority"})}).result();
for (const [url,signal] of [[wrapped,undefined],[wrapped+"/other",peek.signal],[baseUrl,peek.signal]])
  assert.equal((await send(url,signal)).stopReason,"error");
assert.deepEqual(lookups,[]);
for (const code of [401,503,200]) {
  status = code;
  assert.equal((await send(wrapped,peek.signal)).stopReason,code === 200 ? "stop" : "error");
}
status = 401;
assert.equal((await send(baseUrl)).stopReason,"stop");
assert.deepEqual(lookups,["peek","peek","peek","request","request"]);
assert.equal(requests.length,5);
assert.ok(requests.every(r=>r.url === baseUrl+"/codex/responses" && !JSON.stringify(r).includes("qq-no-refresh")));
assert.equal(requests.at(-1).headers["x-codex-routing-hint"],`model=${modelId};tier=priority`);
assert.equal(requests.at(-1).body,requests.at(-2).body);
assert.notEqual(requests.at(-1).headers.authorization,requests.at(-2).headers.authorization);
assert.ok(requests.slice(0,3).every(r=>!r.headers["x-codex-routing-hint"]));
console.log("Offline Codex: no marker leakage, speculative 401/503 single attempt; foreground 401 retry and Fast intact.");
// Real SDK, scripted streams. Delays only model useful overlap, not live speed.
let serial = 0;
async function replay(kind, previous) {
  const dir = `${process.cwd()}/pilot-${++serial}`;
  mkdirSync(dir,{mode:0o700});
  if (kind !== "off") writeFileSync(dir+"/mode",kind === "native" ? "measure" : "pilot",{mode:0o600});
  if (kind === "unsafe") chmodSync(dir+"/mode",0o644);
  if (previous) copyFileSync(previous, dir+"/resume.jsonl");
  const manager = previous ? SessionManager.open(dir+"/resume.jsonl") : SessionManager.create(process.cwd(),dir+"/sessions",{id:"fixture"});
  const original = seed(manager, !!previous, kind === "owner");
  const optOut = kind === "measure-before-launch" || kind === "remove-before-launch";
  const expectStart = !optOut && !["off","unsafe","native","cold","manual"].includes(kind);
  const runtime = await ModelRuntime.create({modelsPath:null, refreshOnCreate:false});
  const foreground = [], wire = [], summaries = [], errors = [], ready = Promise.withResolvers(), release = Promise.withResolvers();
  let observe, session, mark, count=0, cut, before, nativeKept, branchAtCut, interrupt;
  runtime.registerProvider(provider, {
    api:"openai-codex-responses",apiKey:"offline-test",baseUrl,
    models:[{id:modelId,name:"offline",reasoning:true,input:["text"],cost,contextWindow:128000,maxTokens:5000,
      thinkingLevelMap:runtime.getModel(provider,modelId).thinkingLevelMap}],
    streamSimple(model, context, options) {
      const stream = createAssistantMessageEventStream();
      const probe = observe?.(options.signal);
      if (probe?.finish) void stream.result().then(r => probe.finish(r.stopReason === "stop"));
      queueMicrotask(async () => {
        let message;
        try {
          const speculative = model.baseUrl !== baseUrl;
          if (options.cacheRetention === "none") {
            assert.equal(speculative,!!probe?.peek);
            assert.equal(model.baseUrl, (speculative ? "qq-no-refresh:" : "") + baseUrl);
            assert.notEqual(options.sessionId, manager.getSessionId());
            summaries.push({speculative,signal:options.signal,body:JSON.stringify(context.messages)});
            if (speculative && (interrupt || ["late","steer","stop","idle"].includes(kind))) {
              ready.resolve();
              await release.promise; // adversarial success even after cancellation
            } else {
              if (["ready","native"].includes(kind)) await delay(40);
              if (speculative && kind === "failed") throw new Error("synthetic error");
            }
            message = assistant([text("Decision: blue")]);
          } else {
            assert.equal(probe,undefined);
            assert.equal(options.sessionId,manager.getSessionId());
            // Dynamic timestamps are not part of provider messages.
            foreground.push(JSON.stringify(context.messages,(k,v)=>k === "timestamp" || k === "durationMs" ? undefined : v));
            count++;
            if (count <= 2 && ["native","ready"].includes(kind)) {
              const out = await adapterProvider.streamSimple(model,context,options).result();
              assert.equal(out.stopReason,"stop",out.errorMessage);
              wire.push(requests.at(-1).body);
            }
            if (count === 2 && (optOut || ["native","ready"].includes(kind))) {
              await delay(150); // same work in both cases, never wait for the summary
            } else if (count === 2 && expectStart) {
              await Promise.race([ready.promise,delay(1500,undefined,{ref:false}).then(()=>{throw Error("no candidate")})]);
              await delay(5);
              interrupt?.(); // exercise the extension's lifecycle handlers without changing the live host
              if (kind === "edit") manager.appendContextEdit(original,{content:"red"});
              if (kind === "settings") settingsManager.applyOverrides({compaction:{...settings,keepRecentTokens:2001}});
              if (kind === "steer" || kind === "correct") await session.prompt("Owner correction",{streamingBehavior:"steer"});
              if (kind === "stop") void session.abort();
            }
            const final = count > 2 || (count === 2 && ["final","idle","stop"].includes(kind));
            message = assistant([final ? text("Answer") : tool("tick","tick-"+count)],
              count === 1 ? 117500 : count === 2 && kind !== "idle" ? 118010 : 1000);
            if (count === 2) mark = performance.now();
            if (count === 2 && kind === "overflow") {
              message = {...assistant([]),stopReason:"error",errorMessage:"exceeds the context window"};
              stream.push({type:"error",reason:"error",error:message});
              return;
            }
          }
          stream.push({type:"start",partial:message});
          stream.push({type:"done",reason:message.stopReason,message});
        } catch (e) {
          if (e.message !== "synthetic error") errors.push(e);
          message = {...assistant([text("")]),stopReason:"error",errorMessage:e.message};
          stream.push({type:"error",reason:"error",error:message});
        } finally {
          stream.end();
          if (probe?.peek) ready.resolve();
        }
      });
      return stream;
    }
  });
  const settingsManager = SettingsManager.inMemory({retry:{enabled:false},compaction:settings});
  const resourceLoader = new DefaultResourceLoader({cwd:process.cwd(),agentDir:process.env.PI_CODING_AGENT_DIR,settingsManager,
    noExtensions:true,noSkills:true,noPromptTemplates:true,noThemes:true,noContextFiles:true,systemPrompt:"Fixture",
    extensionFactories:[pi => {
      observe = globalThis.recordPilot({...pi, on(event,handler) {
        if (event === kind) interrupt = handler;
        return pi.on(event,handler);
      }},dir,kind === "cold" ? undefined : ()=>true);
      // The preceding handler has scheduled preparation, not yet started a stream.
      if (optOut) pi.on("turn_start", ({turnIndex}) => {
        if (turnIndex !== 1) return;
        if (kind === "remove-before-launch") unlinkSync(dir+"/mode");
        else writeFileSync(dir+"/mode","measure");
      });
      if (kind === "owner") pi.on("message_end", e => e.message.role === "user" ? {message:{...e.message,qqDelivery:{}}} : undefined);
      pi.on("session_before_compact", e => {
        before = e.preparation.tokensBefore;
        nativeKept = e.preparation.firstKeptEntryId;
        branchAtCut = e.branchEntries;
      });
      pi.on("session_compact", e => { cut = e.compactionEntry; });
    }]});
  await resourceLoader.reload();
  ({session} = await createAgentSession({modelRuntime:runtime,model:runtime.getModel(provider,modelId),thinkingLevel:"xhigh",
    settingsManager,sessionManager:manager,resourceLoader,noTools:"builtin",
    customTools:[{name:"tick",label:"tick",description:"fixture",parameters:{type:"object",properties:{}},
      execute:async id=>({content:[text(id === "tick-2" ? id + "x".repeat(kind === "large" ? 20000 : 3400) : id)],details:{}})}]}));
  await session.bindExtensions({mode:"rpc",onError:e=>errors.push(e)});
  const start = performance.now();
  if (kind === "manual") await session.compact("manual focus");
  else await session.prompt("Keep the new direction.");
  const elapsed = Math.round(performance.now()-mark), total = Math.round(performance.now()-start);
  const hit = ["ready","final","owner"].includes(kind);
  release.resolve();
  await delay(1);
  session.dispose();
  assert.deepEqual(errors,[],kind+": "+errors.map(e=>e.message));
  const speculative = summaries.filter(s=>s.speculative);
  if (interrupt || ["late","steer","stop","idle"].includes(kind)) assert.equal(speculative[0].signal.aborted,true);
  if (["stop","idle"].includes(kind)) { assert.equal(cut,undefined); return; }
  const path = manager.getSessionFile();
  copyFileSync(path,dir+"/verify.jsonl");
  const reopened = SessionManager.open(dir+"/verify.jsonl");
  const saved = reopened.getBranch().findLast(e=>e.type === "compaction");
  assert.equal(saved.id,cut.id);
  assert.equal(!!saved.fromHook,hit,kind);
  assert.equal(saved.tokensBefore,before);
  if (hit) {
    const at = branchAtCut.findIndex(e=>e.id === saved.firstKeptEntryId);
    if (kind === "ready") assert.ok(at >= 0 && at < branchAtCut.findIndex(e=>e.id === nativeKept));
    const wanted = branchAtCut.slice(at).filter(e=>e.type === "message" && e.message.role !== "system").map(e=>e.message);
    const retained = reopened.buildSessionProjection().entries.filter(e=>e.sourceEntry.type === "message").flatMap(e=>e.messages);
    assert.deepEqual(retained.slice(0,wanted.length), JSON.parse(JSON.stringify(wanted)));
    const open = new Set();
    for (const m of retained) {
      if (m.role === "assistant") for (const b of m.content) if (b.type === "toolCall") open.add(b.id);
      if (m.role === "toolResult") assert.ok(open.delete(m.toolCallId));
    }
    assert.equal(open.size,0);
  }
  assert.deepEqual(saved.details.readFiles,["a"]);
  assert.deepEqual(saved.details.modifiedFiles,previous ? ["b","c"] : ["b"]);
  assert.equal(speculative.length,Number(expectStart));
  assert.equal(summaries.filter(s=>!s.speculative).length,hit ? 0 : kind === "large" ? 2 : 1,kind);
  if (kind === "manual" || kind === "overflow") {
    assert.ok(summaries.at(-1).body.includes(kind === "manual" ? "manual focus" : "Next decision"));
    assert.throws(()=>statSync(dir+"/cuts.json"),{code:"ENOENT"});
    return;
  }
  const visible = JSON.stringify(reopened.buildSessionProjection().messages);
  const context = kind === "large" ? summaries.filter(s=>!s.speculative).map(s=>s.body).join(" ") : visible;
  assert.match(context,/Correction: use green/);
  assert.match(context,/Keep the new direction/);
  if (kind === "steer" || kind === "correct") assert.match(visible,/Owner correction/);
  const call = tool("execute","verify");
  reopened.appendMessage(assistant([call]));
  const dispatch = project({sessionManager:reopened},call.id);
  if (kind === "owner") {
    assert.equal(dispatch.refs.owner,original);
    assert.doesNotMatch(visible,/Preserve blue/);
    assert.equal(dispatch.history[0].content,"Preserve blue");
  } else assert.equal(dispatch.refs.owner,reopened.getBranch().findLast(e=>e.message?.role === "user").id);
  if (["off","unsafe","remove-before-launch","session_shutdown","session_before_fork","session_before_switch"].includes(kind)) {
    assert.throws(()=>statSync(dir+"/cuts.json"),{code:"ENOENT"});
    return;
  }
  const record = dir+"/cuts.json";
  assert.equal(statSync(record).mode & 0o777,0o600);
  const raw = readFileSync(record,"utf8");
  assert.doesNotMatch(raw,/blue|green|history|fixture|tick|qqa|Preserve/);
  const timing = JSON.parse(raw).at(-1);
  assert.equal(timing.hit,Number(hit));
  assert.equal(timing.streams,kind === "large" ? 2 : Number(!hit));
  if (kind === "native") assert.ok(timing.nativeMs >= 35);
  if (optOut) assert.equal(timing.started,0);
  if (kind === "final" || interrupt) assert.equal(timing.replyMs,-1);
  else assert.ok(timing.replyMs >= timing.cutMs);
  if (kind === "ready") assert.ok(timing.ready === 1 && timing.waste === 0);
  if (kind === "late") assert.ok(timing.ready === 0 && timing.waste === 1);
  return {path,foreground,wire,elapsed,total,timing};
}
const baseline = await replay("native");
const ready = await replay("ready");
assert.deepEqual(ready.foreground.slice(0,2),baseline.foreground.slice(0,2));
assert.equal(ready.wire.length,2);
assert.deepEqual(ready.wire,baseline.wire);
for (const r of [baseline,ready]) console.log("Scripted ms:", {postBoundary:r.elapsed,total:r.total,...r.timing});
for (const kind of ["measure-before-launch","remove-before-launch","late","steer","correct","failed","idle","edit","settings","large","stop","final","off","unsafe","owner","cold"]) await replay(kind);
for (const event of ["session_before_tree","session_before_fork","session_before_switch","session_shutdown","model_select","thinking_level_select"]) await replay(event);
await replay("off",ready.path);
await replay("native",ready.path);
await replay("ready",ready.path);
await replay("manual",ready.path);
await replay("overflow",ready.path);
console.log("SDK: matched wire, adoption, owner, opt-out before launch, misses, steering, Stop, lifecycle hooks; restart to prepared/native/manual/overflow passed.");

// Exercise the unmodified extension in the disposable home. Don't publish the
// private thread ID or issue any request through this production registration.
const thread = process.argv[2];
if (thread) {
  Object.assign(process.env, {QQ_PI_PROJECT_ID:"f222c9ae-9138-4e9e-aed8-ac655b6ee144",
    QQ_PI_WORKSPACE:"1", T3_PI_RUNTIME_MODE:"full-access"});
  const dir = `${process.cwd()}/.local/state/qq-workflows/pi-precompute`;
  mkdirSync(dir,{recursive:true,mode:0o700});
  writeFileSync(dir+"/mode","measure",{mode:0o600});
  for (const [id,request,expected] of [[thread,"",true],["sibling","",false],[thread,"child",false]]) {
    process.env.T3CODE_THREAD_ID = id;
    process.env.QQ_PI_REQUEST = request;
    assert.equal(pilotDirectory(),expected ? dir : undefined);
    const loaded = await loadRouter("codex-route.ts");
    assert.equal(loaded.extensions[0].handlers.has("turn_start"),expected);
  }
  console.log("Unmodified router: measurement registered for the Workflows root only, not sibling or worker.");
}
