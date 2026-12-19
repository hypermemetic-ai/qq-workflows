// Run only inside test-execution.sh. An empty process environment, a disposable
// home, and an argv recorder in place of the guard keep all commands synthetic.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { getCurrentTools, getCurrentSystemPrompt } from "@earendil-works/pi-ai";

export async function testControls({open,tool,text,set}) {
  const home = process.env.HOME;
  assert.equal(home,process.env.TMPDIR);
  assert.equal(process.cwd(),join(home,"projects/qq-workflows"));
  mkdirSync(join(home,".local/bin"),{recursive:true});
  writeFileSync(join(home,".local/bin/qq-job"),`#!/usr/bin/env node
const fs = require("node:fs");
const argv = process.argv.slice(2);
const draft = fs.readFileSync(0,"utf8");
fs.appendFileSync("calls",JSON.stringify({argv,draft,lane:process.env.SLOT_LANE,session:process.env.QQ_PI_SESSION_FILE})+"\\n");
if (argv[1] === "node") {
  console.log(argv.includes("--cached") ? "Remote freshness: UNKNOWN (cached mode); ahead/behind below uses cached refs." : "Remote checked: origin at 2026-01-01T00:00:00Z.");
  console.log("On branch topic\\nYour branch is up to date with 'origin/main'.\\n\\nnothing to commit, working tree clean");
} else console.log("checked");
`,{mode:0o700});
  const advise = (mode,draft) => tool("qq_advisor",{mode,draft});
  const record = (action,extra={}) => tool("git",{action,...extra});
  const dispatch = () => tool("execute",{outcome:"Check fixture"});
  const inspect = () => tool("read",{path:"example.txt"});
  const cases = {
    resume:[text("chat")], blocked:[text("chat")], error:["error"], cancel:["cancel"],
    open:[dispatch(),inspect(),text("checked"),text("owner reply")],
    discussion:[text("discuss without a consultation")],
    advice:[advise("consult","unavailable")],
    reporting:[tool("report_issue",{issue:"No T3 route here"})],
    unreviewed:[record("commit",{subject:"No evidence"})],
    denied:[record("push"),tool("qq_record",{action:"status"})],
    record:[dispatch(),inspect(),text("checked"),record("status"),record("cached"),record("commit",{subject:"A literal $(false)",from:"abcde123"}),record("check")],
    retired:[tool("qq_goal",{state:"active",objective:"bogus",next:"bogus"})],
    worker:[dispatch(),advise("advise","worker cannot advise"),text("unapproved"),text("rejected")],
  };
  let count = 0;
  for (const [kind,script] of Object.entries(cases)) {
    const manager=SessionManager.create(process.cwd(),join(home,"sessions"));
    // Older primary sessions can replay tools in incremental system messages.
    if (kind==="resume") manager.appendMessage({role:"system",timestamp:0,content:"Prior profile.",
      toolsAdded:["execute", "execute_outcome", "review", "qq_advisor"].map(name=>({name,description:"Old",parameters:{type:"object",properties:{outcome:{type:"string"}}}}))});
    // A retired session can contain hidden reminders as well as state.
    const owner=manager.appendMessage({role:"user",content:"old request",timestamp:Date.now()});
    const legacy={owner,state:kind==="blocked"?"blocked":"active",objective:"legacy objective",next:"legacy test"};
    manager.appendCustomEntry("qq.goal",legacy);
    manager.appendCustomMessageEntry("qq.continue","Your objective remains open. Next test: legacy test",false);
    manager.appendCustomMessageEntry("fixture","keep other notes",false);
    const session=await open(manager,()=>{},true);
    let attempts=0, cancel;
    const traces=[];
    set(async messages=>{
      if (++attempts > script.length+3) throw new Error("loop");
      traces.push({tools:getCurrentTools(messages).map(t=>t.name).sort(),messages});
      // Even a matching branch owner must not trigger an automatic follow-up.
      if (attempts===1 && kind==="resume") {
        legacy.owner=manager.getBranch().findLast(e=>e.message?.role==="user").id;
        manager.appendCustomEntry("qq.goal",legacy);
      }
      const next=script[attempts-1];
      if (next === "error") throw new Error("provider failure");
      if (next === "cancel") {cancel=session.abort(); throw new Error("cancel");}
      return next ?? text("would stop");
    });
    await session.prompt("fixture");
    await cancel;
    session.dispose();
    const resumed = SessionManager.open(manager.getSessionFile());
    const entries = resumed.getBranch();
    const goal = entries.findLast(e=>e.customType === "qq.goal")?.data;
    const errors = entries.filter(e=>e.type === "message" && e.message.role === "toolResult" && e.message.isError);
    console.log("control",kind,"requests",attempts,"errors",errors.length);
    assert.deepEqual(goal,legacy);
    assert.equal(entries.filter(e=>e.customType==="qq.goal").length,kind==="resume"?2:1);
    assert.equal(entries.filter(e=>e.customType==="qq.continue").length,1);
    assert.equal(attempts,script.length + (script.at(-1)?.type==="toolCall" ? 1 : 0),kind);
    for (const trace of traces) {
      assert.doesNotMatch(getCurrentSystemPrompt(trace.messages),/legacy objective/);
      assert.doesNotMatch(JSON.stringify(trace.messages),/legacy test/);
      if (trace.tools.includes("execute")) {
        assert.match(JSON.stringify(trace.messages),/keep other notes/);
        assert.deepEqual(trace.tools,["execute","git"]);
        const declared = trace.messages.flatMap(m => m.toolsAdded ?? []).filter(t=>t.name.startsWith("execute"));
        assert.deepEqual(declared.map(t=>t.parameters.required), [["task"]]);
      } else {
        // Only the lead keeps unrelated custom notes. Workers inherit the projected conversation.
        assert.doesNotMatch(JSON.stringify(trace.messages),/keep other notes/);
        assert.ok(!trace.tools.some(t=>t.startsWith("qq_")));
      }
    }
    assert.equal(!!errors.length,["retired","worker","advice","reporting","unreviewed","denied"].includes(kind),kind);
    if (kind === "denied") assert.equal(errors.length,2);
    if (kind === "record") {
      const [live,cached] = entries.flatMap(e=>e.message?.toolName==="git" ? [e.message] : []);
      assert.match(live.content[0].text,/^Clean: topic = origin\/main\. Remote checked: origin at /);
      assert.match(cached.content[0].text,/^Clean: topic = origin\/main\. Cached; remote freshness unknown\.$/);
      assert.match(cached.details.output,/ahead\/behind below uses cached refs/);
    }
    if (["resume","blocked"].includes(kind)) {
      const next = await open(resumed,()=>{},true);
      const after=[];
      set(async messages=>{
        after.push([getCurrentSystemPrompt(messages),messages]);
        return text("wait");
      });
      await next.prompt("hold");
      next.dispose();
      assert.equal(after.length,1);
      assert.doesNotMatch(JSON.stringify(after),/legacy objective|legacy test/);
      assert.ok(!getCurrentTools(after[0][1]).some(t=>["review","qq_advisor"].includes(t.name)));
    }
    count++;
  }
  const calls=readFileSync("calls","utf8").trim().split("\n").map(JSON.parse);
  for (const {argv,lane,session} of calls) {
    assert.equal(argv[0],"--");
    assert.equal(lane,"light");
    assert.equal(SessionManager.open(session).getSessionFile(),session);
    if (argv[3] === "tools/change_record.py") {
      assert.equal(argv[4],"--pi-session");
      assert.equal(argv[5],session);
    }
  }
  assert.ok(!calls.some(c=>c.argv.includes("No evidence")));
  assert.equal(calls.length,4);
  assert.ok(calls.every(c=>!c.draft));
  assert.deepEqual(calls.at(-2).argv.slice(6),["commit","-m","A literal $(false)","--from","abcde123"]);
  assert.deepEqual(calls.at(-1).argv.slice(6),["check","HEAD"]);
  // Guard stderr can include secrets. Permit known diagnoses, never the original lines.
  const manager = SessionManager.create(process.cwd(),join(home,"sessions"));
  const session = await open(manager,()=>{},true);
  const stub = readFileSync(join(home,".local/bin/qq-job"));
  const failures = [
    ["status", "fatal: couldn't find remote ref refs/heads/PRIVATE", "Upstream ref missing"],
    ["check", "PRIVATE\nChange record unavailable: Remove sensitive text from the commit description", "Remove sensitive text"],
    ["check", "Change record unavailable: PRIVATE", "Unrecognized failure (exit 9)"],
  ];
  for (const [action,stderr,reason] of failures) {
    writeFileSync(join(home,".local/bin/qq-job"), `#!/usr/bin/env node\nconsole.error(${JSON.stringify(stderr)}); process.exit(9)`);
    set(async messages=>messages.at(-1).role === "toolResult" ? text("failed") : record(action));
    await session.prompt("Check the guard");
    const {message} = manager.getBranch().findLast(e=>e.message?.role === "toolResult");
    assert.ok(message.isError && message.content[0].text.includes(`git ${action} control failed: ${reason}`));
    assert.doesNotMatch(JSON.stringify(message),/PRIVATE/);
  }
  session.dispose();
  writeFileSync(join(home,".local/bin/qq-job"),stub);
  console.log(count,"control cases, guarded arguments, clean status and safe failure reasons verified");
}
