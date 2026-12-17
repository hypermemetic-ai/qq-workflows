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
  const start = () => tool("qq_goal",{state:"active",objective:"Make the marker visible",next:"Check the marker"});
  const block = () => tool("qq_goal",{state:"blocked",next:"Owner hold"});
  const done = () => tool("qq_goal",{state:"done",evidence:"Read fixture"});
  const advise = (mode,draft) => tool("qq_advisor",{mode,draft});
  const record = (action,extra={}) => tool("qq_record",{action,...extra});
  const dispatch = () => tool("execute_outcome",{outcome:"Check fixture"});
  const inspect = () => tool("read",{path:"example.txt"});
  const cases = {
    resume:[start()], blocked:[start(),block()], error:[start(),"error"], cancel:[start(),"cancel"],
    open:[start(),dispatch(),inspect(),text("checked")],
    missing:[start(),advise("finish","without a result"),done()],
    progress:[start(),dispatch(),inspect(),text("checked"),advise("finish","progress"),done()],
    failed:[start(),advise("finish","fail")],
    finish:[start(),dispatch(),inspect(),text("checked"),advise("consult","think"),
      advise("advise","draft"),advise("finish","evidence"),done()],
    unreviewed:[record("commit",{subject:"No evidence"})],
    record:[dispatch(),inspect(),text("checked"),record("status"),record("cached"),record("commit",{subject:"A literal $(false)",from:"abcde123"}),record("check")],
    worker:[dispatch(),tool("qq_goal",{state:"active",objective:"bogus",next:"bogus"}),text("unapproved")],
  };
  let count = 0;
  for (const [kind,script] of Object.entries(cases)) {
    const manager=SessionManager.create(process.cwd(),join(home,"sessions"));
    const session=await open(manager,()=>{},true);
    let attempts=0, cancel;
    const traces=[];
    set(async messages=>{
      if (++attempts > script.length+3) throw new Error("loop");
      traces.push({tools:getCurrentTools(messages).map(t=>t.name).sort(),messages});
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
    const reminders = entries.filter(e=>e.customType === "qq.continue" && e.type === "custom");
    const errors = entries.filter(e=>e.type === "message" && e.message.role === "toolResult" && e.message.isError);
    const expected = ["resume","missing","progress","open","failed"].includes(kind) ? 1 : 0;
    console.log("control",kind,"requests",attempts,"reminders",reminders.length,"errors",errors.length);
    assert.equal(reminders.length,expected,kind);
    assert.ok(attempts <= script.length+2);
    for (const trace of traces) {
      if (trace.tools.includes("execute_outcome")) {
        assert.deepEqual(trace.tools,["execute_outcome","qq_advisor","qq_goal","qq_record"]);
      } else assert.ok(!trace.tools.some(t=>t.startsWith("qq_")));
    }
    assert.equal(goal?.state,kind === "finish" ? "done" : ["blocked","cancel"].includes(kind) ? "blocked" :
      ["record","worker","unreviewed"].includes(kind) ? undefined : "active");
    if (["missing","progress","worker","failed","unreviewed"].includes(kind)) assert.ok(errors.length);
    if (kind === "resume") {
      const next = await open(resumed,()=>{},true);
      const after=[];
      set(async messages=>{
        after.push(getCurrentSystemPrompt(messages));
        return after.length === 1 ? tool("qq_goal",{state:"read"}) : text("wait");
      });
      await next.prompt("hold");
      next.dispose();
      assert.equal(after.length,2);
      assert.match(after[0],/Make the marker visible/);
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
  assert.deepEqual(calls.at(-2).argv.slice(6),["commit","-m","A literal $(false)","--from","abcde123"]);
  assert.deepEqual(calls.at(-1).argv.slice(6),["check","HEAD"]);
  assert.deepEqual(calls.find(c=>c.draft.startsWith("think")).argv.slice(4),["--advise","--consult"]);
  assert.deepEqual(calls.find(c=>c.draft.startsWith("draft")).argv.slice(4),["--advise"]);
  assert.deepEqual(calls.find(c=>c.draft.startsWith("evidence")).argv.slice(4),["--advise","--finish"]);
  console.log(count,"control cases, guarded arguments verified");
}
