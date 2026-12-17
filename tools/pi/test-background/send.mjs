import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
const base = process.env.QQ_PI_DISPOSABLE;
if (
  !base ||
  base !== process.env.HOME ||
  base + "/.t3" !== process.env.T3CODE_HOME ||
  JSON.parse(readFileSync(base + "/.t3/userdata/server-runtime.json")).port !== Number(process.argv[3])
)
  throw Error("Expected disposable server");
const auth = JSON.parse(
  execFileSync(process.argv[2], [
    "auth",
    "session",
    "issue",
    "--scope",
    "orchestration:read",
    "--scope",
    "orchestration:operate",
    "--ttl",
    "2m",
    "--label",
    "fixture",
    "--json",
  ]),
);
function projectModel(instanceId, effort) {
  const codex = instanceId === 'codex';
  return {instanceId, model:(codex ? '' : 'openai-codex/') + 'gpt-6.3-astra',
    options:[{id:codex ? 'reasoningEffort' : 'thinking',value:effort}]};
}
const s = new WebSocket("ws://127.0.0.1:" + process.argv[3] + "/ws?orchestrationProtocol=2", {
  headers: { authorization: "Bearer " + auth.token },
});
s.onopen = () =>
  s.send(
    JSON.stringify({
      _tag: "Request",
      id: "1",
      tag: "orchestration.dispatchCommand",
      headers: [],
      payload: process.argv[5] === "--project-fixture"
        ? { type: "thread.create", createdBy:"user", creationSource:"web", commandId: crypto.randomUUID(),
            threadId:process.argv[4], projectId:process.argv[6], title:"Project fixture", branch:null, worktreePath:null,
            runtimeMode:"full-access", interactionMode:"default", modelSelection:projectModel('codex',process.argv[7]) }
        : process.argv[5] === "--project-switch"
        ? { type:"thread.model-selection.set", commandId:crypto.randomUUID(),threadId:process.argv[4],
            modelSelection:projectModel(process.argv[6],process.argv[7]) }
        : process.argv[5] === "--switch-fixture"
        ? { type: "thread.model-selection.set", commandId: crypto.randomUUID(), threadId: process.argv[4],
            modelSelection: {instanceId:"otherPi",model:"openai-codex/gpt-6.3-astra"} }
        : process.argv[5] ? {
            type: "message.dispatch",
            createdBy: "user",
            creationSource: "web",
            commandId: crypto.randomUUID(),
            threadId: process.argv[4],
            messageId: crypto.randomUUID(),
            text: process.argv[5],
            attachments: [],
            dispatchMode: { type: "queue_after_active" },
          }
        : { type: "thread.stop", commandId: crypto.randomUUID(), threadId: process.argv[4] },
    }),
  );
s.onmessage = (e) => {
  for (const a of [JSON.parse(e.data)].flat()) {
    if (a._tag === "Ping") s.send('{"_tag":"Pong"}');
    if (a._tag === "Exit") {
      console.log(a.exit._tag);
      s.close();
      process.exitCode = Number(a.exit._tag !== "Success");
    }
  }
};
