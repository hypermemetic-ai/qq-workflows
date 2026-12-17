// Opt in with run.py --compact. Pi owns the thresholds, cut, summary requests
// and saved projection. The offline provider supplies text and a token estimate.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

export function compactionProbe(pi, log, body) {
  let cancelled = false, cuts = 0, prompts = 0;
  let prefix = [];
  pi.on("session_before_compact", () => {
    if (!cancelled) {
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
        assert.equal(user.filter(s => s === "Correction 1: Use the second source.").length, 1, "correction count");
      } else {
        assert.ok(raw && user.includes("BEGIN-CANARY:history"), "missing inherited prefix");
      }
      assert.equal(user.filter(s => s === "Check the private fixture.").length, 1, "brief count");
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
