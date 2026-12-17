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
if (draft.startsWith("fail")) process.exit(2);
console.log(JSON.stringify(draft.startsWith("progress") ? {proceed:"progress"} : {ready:"reviewed"}));
`,{mode:0o700});
  const advise = (mode,draft) => tool("qq_advisor",{mode,draft});
  const record = (action,extra={}) => tool("qq_record",{action,...extra});
  const dispatch = () => tool("execute_outcome",{outcome:"Check fixture"});
  const inspect = () => tool("read",{path:"example.txt"});
  const cases = {
    resume:[text("chat")], blocked:[text("chat")], error:["error"], cancel:["cancel"],
    open:[dispatch(),inspect(),text("checked"),text("owner reply")],
    discussion:[advise("consult","design"),advise("advise","reply"),advise("finish","discussion")],
    progress:[dispatch(),inspect(),text("checked"),advise("finish","progress")],
    failed:[advise("advise","fail")],
    finish:[dispatch(),inspect(),text("checked"),advise("consult","think"),
      advise("advise","draft"),advise("finish","evidence")],
    unreviewed:[advise("finish","advice only"),record("commit",{subject:"No evidence"})],
    record:[dispatch(),inspect(),text("checked"),record("status"),record("cached"),record("commit",{subject:"A literal $(false)",from:"abcde123"}),record("check")],
    retired:[tool("qq_goal",{state:"active",objective:"bogus",next:"bogus"})],
    worker:[dispatch(),advise("advise","worker cannot advise"),text("unapproved"),text("rejected")],
  };
  let count = 0;
  for (const [kind,script] of Object.entries(cases)) {
    const manager=SessionManager.create(process.cwd(),join(home,"sessions"));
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
      assert.match(JSON.stringify(trace.messages),/keep other notes/);
      if (trace.tools.includes("execute_outcome")) {
        assert.deepEqual(trace.tools,["execute_outcome","qq_advisor","qq_record"]);
      } else assert.ok(!trace.tools.some(t=>t.startsWith("qq_")));
    }
    assert.equal(!!errors.length,["retired","worker","failed","unreviewed"].includes(kind),kind);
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
  assert.deepEqual(calls.filter(c=>c.draft).map(c=>c.draft),["design","reply","discussion","progress","fail","think","draft","evidence","advice only"]);
  assert.deepEqual(calls.at(-2).argv.slice(6),["commit","-m","A literal $(false)","--from","abcde123"]);
  assert.deepEqual(calls.at(-1).argv.slice(6),["check","HEAD"]);
  assert.deepEqual(calls.find(c=>c.draft.startsWith("think")).argv.slice(4),["--advise","--consult"]);
  assert.deepEqual(calls.find(c=>c.draft.startsWith("draft")).argv.slice(4),["--advise"]);
  assert.deepEqual(calls.find(c=>c.draft.startsWith("evidence")).argv.slice(4),["--advise","--finish"]);
  console.log(count,"control cases, guarded arguments verified");
}
