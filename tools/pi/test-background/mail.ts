// Script only the inference server. Keep the installed Codex serializer, Pi,
// bridge, T3 projections, journal, hooks, native tools and permissions.
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import { appendFileSync, existsSync, watch, readFileSync, writeFileSync } from "node:fs";
import { zstdDecompressSync } from "node:zlib";
import { randomUUID } from "node:crypto";
const home = process.env.HOME,
  id = process.env.T3CODE_THREAD_ID;
if (!home || home !== process.env.QQ_PI_DISPOSABLE || home + "/.t3" !== process.env.T3CODE_HOME) throw Error("disposable only");
const log = (...a) => appendFileSync(home + "/events", JSON.stringify([id, ...a]) + "\n");
let tag, step;
function gate(key, signal) {
  log("held", key);
  const path = home + "/go-" + key;
  return new Promise((resolve, reject) => {
    const w = watch(home, () => {
      if (existsSync(path)) done(false);
    });
    const abort = () => done(true);
    function done(stop) {
      w.close();
      signal?.removeEventListener("abort", abort);
      stop ? reject(Error("stopped")) : resolve();
    }
    signal?.addEventListener("abort", abort, { once: true });
    if (signal?.aborted) abort();
    else if (existsSync(path)) done(false);
  });
}
export default function fake(pi) {
  // T3 allocates the ID on launch. Enroll only the disposable thread that
  // the controller is starting, before the real bridge checks membership.
  if (id && !process.env.QQ_PI_REQUEST && existsSync(home + "/enroll")) {
    const path = home + "/.local/share/qq-workflows/pi/mail/peers.json";
    writeFileSync(path, JSON.stringify([...JSON.parse(readFileSync(path, "utf8")), id]));
  }
  log("runtime", process.pid);
  pi.on("input", (e) => {
    tag = process.env.QQ_PI_REQUEST ? "CHILD" : e.text.startsWith("Delegated task node:") ? "WAKE" : e.text.split("\n").at(-1);
    step = 0;
  });
  pi.on("tool_call", async (e, ctx) => {
    if (tag === "QUESTION") {
      log("answer", await ctx.ui.input("Fixture colour", "Choice"));
      return;
    }
    if (
      step === 1 &&
      (tag.startsWith("MISS-") ||
        ["BUSY", "STOP", "SWITCH", "MID", "SENDER", "ABORT", "BLOCKED", "MOVED", "BATCH", "FAILNOTE", "FAILREPLY", "MIX", "RECOVER", "HOLD"].includes(tag))
    )
      await gate(tag, ctx.signal);
  });
  pi.on("tool_result", async (e, ctx) => {
    if ((tag === "DELAY" && step === 4 || tag === "STOP-REPLY" && step === 2) && e.toolName === "peer_mail")
      await gate(tag + "-result", ctx.signal);
    if ((tag === "MID" || tag === "ABORT") && e.toolName === "peer_mail") await gate(tag + "-result", ctx.signal);
  });
  pi.on("tool_execution_end", (e) => log("tool", tag, e.toolName, e.isError, e.isError ? e.result.content[0].text.slice(-150) : ""));
  pi.on("before_provider_request", (e) => {
    appendFileSync(home + "/base", JSON.stringify([tag, e.payload]) + "\n");
  });
  pi.on("session_compact", () => log("compact", tag));

  pi.on("before_agent_start", () => {
    log("enabled", tag, pi.getActiveTools().includes("peer_mail"));
    if (process.env.QQ_PI_REQUEST) log("workerTools", pi.getActiveTools());
  });
  const builtin = builtinProviders().find((p) => p.id === "openai-codex");
  const token =
    "test." +
    Buffer.from(JSON.stringify({ "https://api.openai.com/auth": { chatgpt_account_id: "dummy" } })).toString("base64") +
    ".notasignature";
  async function fetch(url, init) {
    if (url !== "https://chatgpt.com/backend-api/codex/responses" || !init.headers.get("authorization").endsWith(".notasignature"))
      throw Error("refused");
    const raw = typeof init.body === "string" ? init.body : zstdDecompressSync(init.body).toString("utf8");
    const r = JSON.parse(raw),
      rid = "resp_" + randomUUID(),
      k = randomUUID().replaceAll("-", "");
    const summary =
      tag === "DELAY" && r.input.some((m) => m.role === "user" && /<conversation>|# Conversation/.test(JSON.stringify(m)));
    appendFileSync(home + "/wire", JSON.stringify([summary ? "SUMMARY" : tag, r]) + "\n");
    if (((tag.startsWith("MISS-") || ["FAILNOTE", "FAILANSWER", "PARTIAL"].includes(tag)) && step === 1) ||
        (["FAILREPLY", "FAIL-REPLY"].includes(tag) && step === 2)) {
      log("rejected", tag);
      return new Response(JSON.stringify({ error: { message: "fixture refusal" } }), { status: 400 });
    }
    const plan = tag === "WAKE" || tag === "CHILD" ? [] : JSON.parse(readFileSync(home + "/plan-" + tag, "utf8"));
    const args = summary ? null : plan[step++];
    const item = args
      ? {
          type: "function_call",
          id: "fc_" + k,
          call_id: "call_" + k,
          status: "completed",
          name: args === "work" ? "mcp__t3-code__t3_thread_read" : args.outcome ? "execute" : "peer_mail",
          arguments: JSON.stringify(
            args === "work" ? { threadId: id, view: "activity", limit: 1, runLimit: 1, maxCharsPerItem: 80 } : args,
          ),
        }
      : {
          type: "message",
          role: "assistant",
          id: "msg_" + k,
          status: "completed",
          content: [{ type: "output_text", text: summary ? "Other work summarized." : "Done", annotations: [] }],
        };
    const usage =
      !summary && tag === "DELAY" && step === 1 ? { input_tokens: 262000, output_tokens: 60, total_tokens: 262060 } : undefined;
    const events = [
      { type: "response.created", response: { id: rid } },
      { type: "response.output_item.done", output_index: 0, item },
      { type: "response.completed", response: { status: "completed", id: rid, output: [item], usage } },
    ];
    return new Response(events.map((e) => "event: " + e.type + "\ndata: " + JSON.stringify(e) + "\n\n").join(""), {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    });
  }
  const opts = (o) => ({ ...o, apiKey: token, transport: "sse", maxRetries: 0, fetch });
  pi.registerProvider({
    ...builtin,
    auth: {
      apiKey: {
        name: "Fake",
        async check() {
          return { type: "api_key", source: "Fake" };
        },
        async resolve() {
          return { auth: { headers: {} } };
        },
      },
    },
    stream(m, c, o) {
      return builtin.stream(m, c, opts(o));
    },
    streamSimple(m, c, o) {
      return builtin.streamSimple(m, c, opts(o));
    },
  });
}
