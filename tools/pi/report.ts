// A reporting child can inspect the inherited evidence and prepare one case.
// It cannot choose a destination, read arbitrary files, message T3 or repair the issue.
import { existsSync, readFileSync, realpathSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { isDeepStrictEqual } from "node:util";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { hash, requireOk, type Grant, type Inbox, type Snapshot } from "./handoff.ts";

const home = () => process.env.T3CODE_HOME || join(homedir(), ".t3");
const folder = () => join(home(), "workflow-support");
const read = (path: string) => readFileSync(path, "utf8").replace(/^\uFEFF/, "");

// The Pi launcher is local to the receiving Workflows project. Pin the
// registered seat at dispatch, then revalidate it before writing a receipt.
export function destination(project: string): Inbox {
  const { environmentId, inbox } = JSON.parse(read(join(folder(), "registry.json")));
  const local = read(join(home(), "userdata/environment-id")).trim();
  requireOk(local && local === environmentId && local === inbox?.environmentId && inbox.threadId,
    "No local Workflows intake.");
  const db = new DatabaseSync(join(home(), "userdata/statev2.sqlite"), { readOnly: true });
  try {
    requireOk(db.prepare(`SELECT 1 FROM orchestration_v2_projection_threads
      WHERE thread_id=? AND project_id=? AND deleted_at IS NULL AND archived_at IS NULL
      AND json_extract(payload_json,'$.lineage.relationshipToParent') IS NOT 'subagent'`)
      .get(inbox.threadId, project), "No active Workflows inbox.");
    return { environmentId, threadId: inbox.threadId };
  } finally {
    db.close();
  }
}

export const reportTools = ["case_evidence", "prepare_case"];
export const reporting = "\nThis is a private process report, not a request for advice or repair. " +
  "Use case_evidence to locate the relevant observation in the inherited conversation. " +
  "If supported, use prepare_case once with a brief paraphrase of expected versus observed behavior. " +
  "Never include secrets, transcripts, commands or raw tool output. End the turn to submit. " +
  "If unsupported, stop without preparing a case. Do not delegate or take any other action.";

export function reporter(pi: ExtensionAPI, snapshot: Snapshot, grant: Grant, worker: string) {
  const evidence = snapshot.history.map((m, index) => ({
    index, role: m.role,
    ...(m.role === "toolResult" ? { tool: m.toolName, failed: m.isError } : {}),
  }));
  const inspected = new Set<number>();
  let prepared: { topic: string; finding: string; index: number } | undefined;
  const reply = (text: string) => ({ content: [{ type: "text" as const, text }], details: {} });
  pi.registerTool({
    name: "case_evidence", label: "locate evidence", exposure: "model-only", executionMode: "sequential",
    description: "Index up to 24 inherited messages, most recent page by default. Match their roles to the conversation.",
    parameters: Type.Object({ before: Type.Optional(Type.Integer({ minimum: 1 })) }),
    async execute(_id, { before }) {
      const end = Math.min(before ?? evidence.length, evidence.length);
      const page = evidence.slice(Math.max(0, end - 24), end);
      for (const item of page) inspected.add(item.index);
      return reply(JSON.stringify(page));
    },
  });
  pi.registerTool({
    name: "prepare_case", label: "prepare private case", exposure: "model-only", executionMode: "sequential",
    description: "Cite an inspected index and summarize one observed process failure. Do not quote messages or paste logs.",
    parameters: Type.Object({
      index: Type.Integer({ minimum: 0 }), topic: Type.String({ minLength: 1, maxLength: 120 }),
      finding: Type.String({ minLength: 1, maxLength: 600 }),
    }, { additionalProperties: false }),
    async execute(_id, { index, topic, finding }) {
      requireOk(!prepared && inspected.has(index), "Expected one case citing inspected evidence.");
      for (const field of [topic, finding]) {
        requireOk(field.trim() && !/[\p{Cc}\p{Zl}\p{Zp}]|```|Bearer\s|-----BEGIN |\b(?:sk-|ghp_)\S{12}/iu.test(field),
          "Only single-line private summaries, not transcripts or credentials.");
      }
      // Reject a pasted source line, including lines from multiline tool output.
      for (const message of snapshot.history) {
        const parts = typeof message.content === "string" ? [message.content] :
          message.content.flatMap(part => part.type === "text" ? [part.text] : []);
        for (const line of parts.flatMap(part => part.split(/\r?\n/))) {
          const text = line.trim();
          requireOk(text.length < 24 || (!finding.includes(text) && !topic.includes(text)), "Paraphrase the evidence.");
        }
      }
      prepared = { index, topic: topic.trim(), finding: finding.trim() };
      return reply("Prepared. End the turn for verified submission.");
    },
  });

  return {
    reset() { inspected.clear(); prepared = undefined; },
    submit(authorize: () => string) {
      const inbox = grant.inbox;
      requireOk(inbox && prepared);
      const { index, topic, finding } = prepared;
      const id = "issue-" + hash(grant.request);
      // Only the registered local inbox. A new installation has no timer to create its journal.
      const path = join(folder(), "cases.sqlite");
      if (!existsSync(path)) {
        const dir = statSync(folder());
        requireOk(realpathSync(folder()) === folder() && dir.uid === process.getuid?.() && !(dir.mode & 0o022));
        requireOk(isDeepStrictEqual(destination(snapshot.project), inbox));
        authorize();
        try {
          writeFileSync(path, "", { flag: "wx", mode: 0o600 });
        } catch (error) {
          if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
        }
      }
      requireOk(realpathSync(path) === path);
      const db = new DatabaseSync(path);
      try {
        db.exec("PRAGMA busy_timeout=500; BEGIN IMMEDIATE");
        requireOk(isDeepStrictEqual(destination(snapshot.project), inbox));
        const run = authorize();
        const body = `[workflow case] Pi fork ${id}\nReporter: Pi fork for thread ${grant.thread} in environment ${inbox.environmentId}` +
          `\nRun: ${run}\nSource: Pi ${grant.parent}#${grant.owner}, fork ${worker} inherited index ${index}` +
          `\nTopic: ${topic}\nFinding: ${finding}`;
        // The historical table name keeps earlier reports and their case IDs readable.
        db.exec(`CREATE TABLE IF NOT EXISTS advisor_inbox (
          inbox TEXT NOT NULL, id TEXT NOT NULL, report TEXT NOT NULL,
          received TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
          notice TEXT, PRIMARY KEY(inbox,id))`);
        db.prepare(`INSERT INTO advisor_inbox(inbox,id,report,notice) VALUES(?,?,?,?)
          ON CONFLICT(inbox,id) DO NOTHING`).run(inbox.threadId, id, body,
          inbox.threadId === grant.thread ? "local receipt" : null);
        requireOk(db.prepare("SELECT report FROM advisor_inbox WHERE inbox=? AND id=?").get(inbox.threadId, id)?.report === body);
        db.exec("COMMIT");
        return `Recorded in the private Workflows inbox: ${id}. No repair was requested.`;
      } finally {
        db.close(); // rolls back an uncommitted transaction
      }
    },
  };
}
