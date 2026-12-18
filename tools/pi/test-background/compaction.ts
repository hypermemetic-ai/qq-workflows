// Opt in with run.py --compact. Pi owns the thresholds, cut, summary requests
// and saved projection. The offline provider supplies text and a token estimate.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { appendFileSync } from "node:fs";
import { zstdDecompressSync } from "node:zlib";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";

// Use the installed Codex serializer with a synthetic identity. Intercept
// the body in memory; never send it or record headers.
const codex = builtinProviders().find(p => p.id === "openai-codex");
const account = {"https://api.openai.com/auth": {chatgpt_account_id:"fixture"}};
const apiKey = `test.${Buffer.from(JSON.stringify(account)).toString("base64")}.offline`;

export function compactionProbe(pi, log, body) {
  let cancelled = false, cuts = 0, prompts = 0;
  let prefix = [];
  pi.on("session_before_compact", () => {
    if (!cancelled && !process.env.QQ_PI_TEST_CHECKPOINT) {
      cancelled = true;
      log("compact", "cancelled");
      return { cancel: true };
    }
  });
  pi.on("session_compact", ({ fromExtension }) => {
    log("compact", fromExtension ? "extension" : "saved", ++cuts);
    prefix = [];
    prompts = 0;
  });
  return {
    async wire(model, ctx, options, summary) {
      let payload;
      const result = await codex.streamSimple(model, ctx, {
        apiKey, transport:"sse", maxRetries:0, reasoning:options.reasoning, onPayload:options.onPayload,
        async fetch(_url, init) {
          payload = JSON.parse(typeof init.body === "string" ? init.body : zstdDecompressSync(init.body).toString());
          return new Response('data: {"type":"response.completed","response":{"id":"resp_test","status":"completed","output":[]}}\n\n',
            {headers:{"content-type":"text/event-stream"}});
        },
      }).result();
      assert.ok(payload, result.errorMessage);
      const items = payload.input.map(m => [m.role || m.type, m.content ? body(m) : m.output || m.name]);
      const row = [cuts, summary, items];
      if (process.env.QQ_PI_TEST_CHECKPOINT) row.push(process.env.QQ_PI_REQUEST);
      appendFileSync(`${process.env.HOME}/wire`, JSON.stringify(row) + "\n");
      return payload;
    },
    more: () => {
      assert.ok(prompts < 10, "compaction did not advance");
      return cuts < 2 || prompts < 2;
    },
    observe(messages, usage) {
      const user = messages.filter(m => m.role === "user").map(body);
      const all = user.join("\n");
      const raw = all.includes("PARENT-BEGIN") && all.includes("PARENT-END");
      const checkpoint = "Inherited design reviewed.";
      if (user.length === 1 && (all.startsWith("<conversation>") || all.startsWith("# Conversation\n"))) {
        // A split turn can produce a separate prefix summary. Only the
        // history summary should see the parent, and only on the first cut.
        log("summary", cuts, raw, all.includes(checkpoint));
        return raw || all.includes(checkpoint) ? checkpoint : "Read worker evidence.";
      }
      const bytes = Buffer.byteLength(JSON.stringify(messages));
      log("prompt", cuts, bytes);
      const visible = messages.filter(m => m.role !== "system");
      if (!cuts && !prompts) {
        const inherited = visible.slice(0, -1);
        log("inherited-hash", createHash("sha256").update(JSON.stringify(inherited)).digest("hex"));
      }
      // One synthetic token per four visible characters. Do not fake a
      // single high-water reading that would conceal a repeated trigger.
      usage.input = Math.ceil(visible.reduce((n, m) => n + body(m).length, 0) / 4);
      usage.totalTokens = usage.input + usage.output;
      if (cuts) {
        assert.ok(!all.includes("PARENT-") && !all.includes("design design"), "raw history returned");
        assert.ok(all.includes(checkpoint), "missing inherited summary");
      } else {
        assert.ok(raw && user.includes("BEGIN-CANARY:history"), "missing inherited prefix");
      }
      assert.ok(JSON.stringify(messages.slice(0, prefix.length)) === JSON.stringify(prefix), "provider prefix changed");
      prefix = structuredClone(messages);
      ++prompts;
      const open = new Set();
      for (const m of messages) {
        if (m.role === "assistant") for (const c of m.content) if (c.type === "toolCall") open.add(c.id);
        if (m.role === "toolResult") assert.ok(open.delete(m.toolCallId), "orphan result");
      }
      assert.equal(open.size, 0, "orphan call");
    },
  };
}
