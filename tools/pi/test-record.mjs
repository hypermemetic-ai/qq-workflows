// Called from the disposable stock SDK fixture. No credentials or remote.
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";

export async function checkRecord(parent,ref) {
  assert.equal(process.cwd(),process.env.TMPDIR + "/projects/qq-workflows");
  const run = (binary,...args) => execFileSync(binary,args,{stdio:["ignore","pipe","pipe"],encoding:"utf8"});
  const git = (...args)=>run("git",...args);
  const record = (...args)=>run("python3","-IB",process.env.TMPDIR + "/change_record.py","--pi-session",ref.parentFile,...args);
  git("init","-q");
  git("config","user.name","Test");
  git("config","user.email","test@example.invalid");
  git("add","fixture-write.txt");
  record("commit","-m","Fixture checked by readback","--from",ref.owner);
  assert.match(git("show","-s","--format=%B"),/Workflow-Record: [a-f0-9]{64}/);
  record("check","HEAD");
  const receipt=record("show","HEAD");
  assert.ok(!receipt.includes("worker-only detail"));
  assert.ok(receipt.includes(ref.workerFile) && receipt.includes(ref.owner));
  const trace = readFileSync(ref.workerFile);
  writeFileSync(ref.workerFile,readFileSync(ref.parentFile));
  assert.throws(()=>record("check","HEAD"),/identity or digest changed/);
  writeFileSync(ref.workerFile,trace);
  const design=readFileSync(ref.parentFile,"utf8");
  const prior = design.split("\n").filter(Boolean).map(JSON.parse);
  const delivery = prior.findIndex(e=>e.message?.toolCallId === ref.call);
  const restore = () => writeFileSync(ref.parentFile,design);
  writeFileSync(ref.parentFile, design.replace("Verify the write.", "Altered limits."));
  assert.throws(()=>record("capture"),/Incomplete Pi execution/);
  restore();
  // Simulate a session spanning the rename. Old calls are evidence, not
  // aliases: changing just the result must not pair it with a new call.
  const dispatches = prior.filter(e=>e.message?.toolName === "execute");
  assert.equal(dispatches.length,2);
  const migrated = structuredClone(prior);
  const save = () => writeFileSync(ref.parentFile,migrated.map(e=>JSON.stringify(e)).join("\n")+"\n");
  for (const entry of dispatches) {
    const msg = entry.message;
    migrated.find(e=>e.id === entry.id).message.toolName = "execute_outcome";
    save();
    assert.throws(()=>record("capture"),/Missing Pi dispatch/);
    const call = migrated.find(e=>e.id === msg.details.callEntry);
    call.message.content.find(c=>c.id === msg.toolCallId).name = "execute_outcome";
    save();
    const digest = record("capture").trim().split(" ").at(-1);
    record("check",digest);
    assert.equal(JSON.parse(record("show",digest)).work.length,2);
  }
  restore();
  console.log("Pi Git receipt: mixed and old dispatch names verified; mismatched names refused");
  writeFileSync(ref.parentFile,prior.slice(0,delivery).map(e=>JSON.stringify(e)).join("\n")+"\n");
  assert.throws(()=>record("check","HEAD"),/No delivered/);
  restore();
  writeFileSync(ref.parentFile,design.replace("current owner correction","altered owner correction"));
  assert.throws(()=>record("check","HEAD"),/Latest owner input missing/);
  restore();
  const tip=parent.getLeafId();
  parent.branch(ref.checkpoint);
  parent.appendCustomEntry("before-second-dispatch",{});
  assert.throws(()=>record("check","HEAD"),/Pi design or evidence changed/);
  parent.branch(dispatches[0].message.details.checkpoint);
  parent.appendCustomEntry("before-first-dispatch",{});
  assert.throws(()=>record("check","HEAD"),/No delivered/);
  parent.branch(tip);
  parent.appendCustomEntry("back",{});
  record("check","HEAD");
  parent.appendMessage({role:"user",content:"Wait.",timestamp:Date.now()});
  assert.throws(()=>record("check","HEAD"),/No delivered/);
  assert.throws(()=>record("commit","-m","Stale","--from",ref.owner),/No delivered/);
  assert.equal(git("rev-list","--count","HEAD").trim(),"1");
  console.log("Pi Git receipt: commit, check, no raw trace, worker swap, missing delivery, changed input, branch and stale check");
}
