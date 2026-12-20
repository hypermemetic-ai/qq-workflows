// Private, single-use rendezvous. T3 owns task lifetime; these files never wake Pi.
import { createHash, createHmac, randomBytes, randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import {
  closeSync,
  existsSync,
  linkSync,
  lstatSync,
  openSync,
  readSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  realpathSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { ExtensionContext } from "@earendil-works/pi-coding-agent";
import { dialogue, profileDir, project, projectInstance, projectName, sharedSeat, trustedWorkspace } from "./execution.ts";

export const model = "openai-codex/gpt-6.3-astra",
  instance = projectInstance;
export const thread = () => process.env.T3CODE_THREAD_ID!;
export function requireOk(condition: unknown, why = "Missing or superseded execution authority."): asserts condition {
  if (!condition) throw new Error(why);
}
export function route(ctx: ExtensionContext) {
  requireOk(
    trustedWorkspace(ctx.cwd, sharedSeat ? ctx.sessionManager.getSessionFile() ?? "" : undefined) &&
      process.env.QQ_PI_PROJECT_ID &&
      (!sharedSeat || ctx.thinkingLevel === process.env.QQ_PI_EFFORT) &&
      ctx.model &&
      `${ctx.model.provider}/${ctx.model.id}` === model &&
      ctx.model.api === "openai-codex-responses" &&
      (ctx.thinkingLevel === "high" || ctx.thinkingLevel === "xhigh"),
  );
  return {
    project: process.env.QQ_PI_PROJECT_ID,
    cwd: ctx.cwd,
    model,
    effort: ctx.thinkingLevel,
  };
}

export type Inbox = { environmentId: string; threadId: string };
export const topicRepository = sharedSeat && projectName && process.env.QQ_PI_PR === `hypermemetic-ai/${projectName}` &&
  !process.env.QQ_PI_MAIN && !process.env.QQ_PI_REQUEST ? process.env.QQ_PI_PR : undefined;
type ProjectBase = { base: string; authorization: string; topic?: {repository:string; from:string; untracked:string} };
export type Snapshot = Pick<ReturnType<typeof project>, "history"> &
  ReturnType<typeof route> & {
    refs: ReturnType<typeof project>["refs"] & {
      continues?: string; projectPin?: string; role?: string; workType?: string;
    };
    thread: string;
    request: string;
    inbox?: Inbox;
    outcome: string;
    system: string;
    fork?: import("./fork.ts").Prefix; // Signed wire witness, never authority.
    audio?: "wav-v1"; // Parent understands, verifies and retires private audio.
    cleanBase?: ProjectBase;
  };
export type Grant = Snapshot["refs"] & {
  request: string;
  thread: string;
  inbox?: Inbox;
  taskId: string;
  childThreadId: string;
  prompt: string;
  // Absent only on grants from parents that put the snapshot tag in the prompt.
  presentation?: { title: string; snapshotHash: string };
  status: "dispatched";
  effort: Snapshot["effort"];
};
export type Failure = "scope-blocked" | "final-check-failed";
export type Correction = {
  revision: number;
  instruction: string;
  owner: string;
  message?: string;
};
// Bind the private snapshot to T3 independently of the local grant. Only
// a one-way digest of its MAC goes into the idempotency key, never the MAC.
export const taskKey = (request: string, digest: string) => `qq-exec-${request}-${digest}`;
export type Receipt = Omit<Grant, "status"> & {
  status: "returned";
  revision: number;
  workerFile: string;
  childSessionFile: string;
  worker: string;
  last: string;
  digest: string;
  errors: number;
  staged?: ProjectBase & {index:string};
};

export type Delivery = Pick<Grant, "request" | "taskId" | "childThreadId"> & {
  status: "ignored" | "failed" | "returned";
  digest?: string;
  revision?: number;
};
export function deliveries(message: object): Delivery[] {
  const d = (message as { qqDelivery?: Delivery | Delivery[] }).qqDelivery;
  return d ? (Array.isArray(d) ? d : [d]) : [];
}

// Recover only the exact bounded finding that the architect already received.
// Never split a combined wake on prose: a child can quote any other envelope.
// A signed return is historical evidence, not acceptance or current authority.
export function inheritedHistory(snapshot: Snapshot) {
  if (snapshot.inbox) return snapshot.history; // case_evidence cites original indices
  const seen = new Set<string>();
  return dialogue(snapshot.history, m => {
    if (m.role !== "user" || "qqOwnerHold" in m || snapshot.refs.inspection) return [];
    const results: string[] = [];
    const parts = typeof m.content === "string" ? [m.content] : m.content.flatMap(p => p.type === "text" ? [p.text] : []);
    for (const d of deliveries(m)) {
      if (d?.status !== "returned" || !Number.isSafeInteger(d.revision) || seen.has(d.request)) continue;
      try {
        const { receipt: r, result } = new Handoff(d.request)
          .read<{ receipt: Receipt; result: string }>("result-" + d.revision);
        if (r.status !== "returned" || r.inbox || r.thread !== snapshot.thread ||
            r.parent !== snapshot.refs.parent || r.parentFile !== snapshot.refs.parentFile ||
            r.request !== d.request || r.taskId !== d.taskId || r.childThreadId !== d.childThreadId ||
            r.revision !== d.revision || !r.digest || r.digest !== d.digest || typeof result !== "string" || result.length > 2400 ||
            !parts.some(part => part.includes(result))) continue;
        results.push(result);
        seen.add(d.request);
      } catch { /* Missing or altered source: never substitute the wake body. */ }
    }
    return results;
  });
}

// No work already in the index may enter a delivery. For a shared project
// also pin the physical branch and pre-existing untracked names: even if
// accidentally staged by a writer, they cannot become approved changes.
export function projectIndex(start?: Snapshot["cleanBase"]) {
  const authorization = start ? start.authorization : topicRepository ? process.env.QQ_PI_PROJECT_PIN : process.env.QQ_PI_MAIN;
  if (!authorization) return;
  try {
    const git = (...args: string[]) => execFileSync("git", ["--no-replace-objects", ...args], {timeout:3000, stdio:["ignore","pipe","ignore"]});
    const base = git("rev-parse", "--verify", "HEAD").toString().trim();
    if (start && base !== start.base) return;
    const raw = git("diff-index", "--cached", "--no-renames", "--no-abbrev", "-z", base, "--");
    if (start ? !raw.length : raw.length) return;
    const repository = start ? start.topic?.repository : topicRepository;
    const pin = { base, index: hash(raw), authorization };
    if (!repository) return pin;
    const from = git("symbolic-ref", "HEAD").toString().trim();
    const untracked = hash(git("ls-files", "-z", "--others", "--exclude-standard"));
    const url = `https://github.com/${repository}.git\n`;
    if (authorization !== process.env.QQ_PI_PROJECT_PIN || repository !== `hypermemetic-ai/${projectName}` ||
        !sharedSeat || (start && (start.topic?.from !== from || start.topic.untracked !== untracked)) ||
        !/^refs\/heads\/(main|t3\/[a-zA-Z0-9][a-zA-Z0-9._-]*)$/.test(from) ||
        git("rev-parse","refs/remotes/origin/main").toString().trim() !== base ||
        git("remote","get-url","--all","origin").toString() !== url ||
        git("remote","get-url","--push","--all","origin").toString() !== url ||
        git("diff","--name-only","-z","--ignore-submodules=none","--").length) return;
    return {...pin,topic:{repository,from,untracked}};
  } catch { /* Missing Git metadata grants no publication. */ }
}
export const hash = (bytes: string | Buffer) => createHash("sha256").update(bytes).digest("hex");
// Old workers only understand full-access jobs. Make them reject a reader
// before tool activation rather than silently ignoring its narrower grant.
export const snapshotDigest = (tag: string, inspection: Grant["inspection"]) =>
  hash(inspection ? `${inspection}:${tag}` : tag);

export function traceHash(path: string) {
  const file = openSync(path, "r"),
    digest = createHash("sha256"),
    buffer = Buffer.alloc(128 * 1024);
  try {
    for (let n; (n = readSync(file, buffer)) > 0;) digest.update(buffer.subarray(0, n));
    return digest.digest("hex");
  } finally {
    closeSync(file);
  }
}

// The signed grant is published only after dispatch returns the actual
// app-owned task and child identifiers. No visible text is a capability.
export class Handoff {
  readonly dir: string;
  readonly id: string;
  constructor(id: string = randomUUID(), create = false) {
    requireOk(/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(id));
    this.id = id;
    const root = join(profileDir, "requests");
    this.dir = join(root, id);
    if (create) {
      mkdirSync(root, { recursive: true, mode: 0o700 });
      mkdirSync(this.dir, { mode: 0o700 });
    }
    for (const path of [root, this.dir]) {
      const s = lstatSync(path);
      requireOk(s.isDirectory() && realpathSync(path) === path && s.uid === process.getuid?.() && !(s.mode & 0o077));
    }
    if (create) this.once("key", randomBytes(32));
  }
  private once(name: string, body: Buffer | string) {
    writeFileSync(join(this.dir, name), body, { flag: "wx", mode: 0o600 });
  }
  private bytes(name: string) {
    const path = join(this.dir, name),
      s = lstatSync(path);
    requireOk(s.isFile() && s.uid === process.getuid?.() && !(s.mode & 0o077));
    return readFileSync(path);
  }
  private sign(name: string, body: string) {
    return createHmac("sha256", this.bytes("key"))
      .update(this.id + ":" + name + ":" + body)
      .digest("hex");
  }
  save(name: string, data: unknown) {
    const body = JSON.stringify(data),
      tag = this.sign(name, body);
    this.once(name, tag + "\n" + body);
    return tag;
  }
  // Publish a complete signed sidecar once, even across worker processes.
  publish(name: string, data: unknown) {
    const body = JSON.stringify(data), tmp = `.writing-${randomUUID()}`;
    this.once(tmp, this.sign(name, body) + "\n" + body);
    try {
      linkSync(join(this.dir, tmp), join(this.dir, name));
      return true;
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code === "EEXIST") return false;
      throw err;
    } finally {
      unlinkSync(join(this.dir, tmp));
    }
  }
  readSigned<T>(name: string) {
    const data = this.bytes(name).toString(),
      tag = data.slice(0, 64),
      body = data.slice(65);
    requireOk(tag === this.sign(name, body));
    return { value: JSON.parse(body) as T, tag };
  }
  read<T>(name: string): T {
    return this.readSigned<T>(name).value;
  }
  // A failure explains an absent result. It is never a receipt or a fallback for a damaged one.
  noteFailure(revision: number, session: string, reason: Failure) {
    try {
      this.publish("failure-" + revision, { session: hash(session), reason });
    } catch { /* Missing evidence stays generic. */ }
  }
  failure(revision: number, session: string, error: NodeJS.ErrnoException): Failure | undefined {
    if (error.code !== "ENOENT" || error.path !== join(this.dir, "result-" + revision)) return;
    try {
      const proof = this.read<{ session: string; reason: Failure }>("failure-" + revision);
      this.current();
      if (this.revision() === revision && proof.session === hash(session) &&
          (proof.reason === "scope-blocked" || proof.reason === "final-check-failed")) return proof.reason;
    } catch { /* Invalid, stale or missing. */ }
  }
  hasResult(revision: number) { return existsSync(join(this.dir, "result-" + revision)); }
  retireMedia(revision: number) {
    requireOk(Number.isSafeInteger(revision) && revision >= 0);
    const base = `media-${revision}`;
    for (const name of readdirSync(this.dir).filter(n => n === base || n.startsWith(base + "-"))) {
      try { unlinkSync(join(this.dir, name)); }
      catch (e) { if ((e as NodeJS.ErrnoException).code !== "ENOENT") throw e; }
    }
  }
  revoke() {
    if (!existsSync(join(this.dir, "revoked"))) this.once("revoked", "");
    if (!projectName) this.retireMedia(this.revision());
  }
  current() {
    requireOk(!existsSync(join(this.dir, "revoked")));
  }
  revision() {
    let n = 0;
    while (existsSync(join(this.dir, `steer-${n + 1}`))) n++;
    return n;
  }
}

function projections() {
  const home = process.env.T3CODE_HOME || join(homedir(), ".t3");
  return new DatabaseSync(join(home, "userdata/statev2.sqlite"), { readOnly: true });
}

// Pi RPC carries text, not message IDs. Bind the signed display copy to
// T3's original run and sender, using the run's opener or the unique send ID.
export function verifyMessage(grant: Grant, delivery?: { message: string; clientRequestId: string }) {
  const db = projections();
  try {
    const identity = delivery
      ? "m.message_id GLOB 'message:mcp:*:thread-send:' || ?"
      : "m.message_id=json_extract(r.payload_json,'$.userMessageId')";
    const row = db.prepare(`SELECT 1 FROM orchestration_v2_projection_messages m
      JOIN orchestration_v2_projection_runs r ON r.run_id=m.run_id AND r.thread_id=m.thread_id
      WHERE r.thread_id=? AND r.ordinal=1 AND r.status='running' AND m.role='user'
        AND json_extract(m.payload_json,'$.createdBy')='agent'
        AND json_extract(m.payload_json,'$.creationSource')='mcp'
        AND json_extract(m.payload_json,'$.senderThreadId')=?
        AND json_extract(m.payload_json,'$.text')=? AND ${identity}`)
      .get(grant.childThreadId, grant.thread, delivery?.message ?? grant.prompt,
        ...(delivery ? [delivery.clientRequestId] : []));
    requireOk(row, "Unverified T3 input.");
  } finally {
    db.close();
  }
}

// Do not authorize from prompt text, a CLI argument or cached MCP output.
// Re-check the running projection on each worker tool and on acceptance.
export function projection(grant: Grant, notification?: string) {
  // A changed pin or a switch to a dedicated provider cannot inherit a
  // shared grant, even when the project and native journal happen to match.
  requireOk(sharedSeat ? grant.thread === sharedSeat && grant.projectPin === process.env.QQ_PI_PROJECT_PIN
    : grant.projectPin === undefined);
  const db = projections();
  try {
    const row = db
      .prepare(`SELECT s.payload_json AS task, c.payload_json AS child, r.status AS parentStatus,
      r.run_id AS runId, json_extract(r.payload_json,'$.rootNodeId') AS root,
      json_extract(r.payload_json,'$.delegatedCompletion.disposition') AS disposition,
      job.status AS childStatus, json_extract(agent.payload_json,'$.nativeThreadRef.nativeId') AS childSessionFile,
      EXISTS (SELECT 1 FROM orchestration_v2_projection_runs a
        JOIN orchestration_v2_projection_messages m ON a.run_id=m.run_id AND a.thread_id=m.thread_id
        WHERE a.thread_id=p.thread_id AND a.status IN ('interrupted','cancelled','failed')
          AND json_extract(m.payload_json,'$.delegatedCompletion.parentRunId')=s.run_id
          AND s.subagent_id IN (SELECT value FROM json_each(m.payload_json,'$.delegatedCompletion.taskIds'))) AS lostWake,
      EXISTS (SELECT 1 FROM orchestration_v2_projection_runs a
        WHERE a.thread_id=p.thread_id AND a.status='queued') AS queued
      FROM orchestration_v2_projection_subagents s
      JOIN orchestration_v2_projection_threads p ON p.thread_id=s.thread_id
      JOIN orchestration_v2_projection_threads c ON c.thread_id=s.child_thread_id
      JOIN orchestration_v2_projection_runs r ON r.run_id=s.run_id AND r.thread_id=p.thread_id
      JOIN orchestration_v2_projection_provider_threads lead
        ON lead.provider_thread_id=r.provider_thread_id AND lead.thread_id=p.thread_id
      LEFT JOIN orchestration_v2_projection_runs job ON job.thread_id=c.thread_id AND job.ordinal=1
      LEFT JOIN orchestration_v2_projection_provider_threads agent
        ON agent.provider_thread_id=job.provider_thread_id AND agent.thread_id=c.thread_id
      WHERE s.thread_id=? AND s.subagent_id=? AND s.child_thread_id=? AND p.project_id=?
        AND json_extract(p.payload_json,'$.activeProviderThreadId')=r.provider_thread_id
        AND json_extract(lead.payload_json,'$.nativeThreadRef.nativeId')=?
        AND json_extract(p.payload_json,'$.modelSelection.model')=?
        AND c.project_id=p.project_id AND c.provider_instance_id=p.provider_instance_id
        AND p.provider_instance_id=? AND p.runtime_mode='full-access' AND c.runtime_mode=p.runtime_mode
        AND p.deleted_at IS NULL AND p.archived_at IS NULL AND c.deleted_at IS NULL AND c.archived_at IS NULL
        AND json_extract(c.payload_json,'$.worktreePath') IS json_extract(p.payload_json,'$.worktreePath')`)
      .get(
        grant.thread,
        grant.taskId,
        grant.childThreadId,
        process.env.QQ_PI_PROJECT_ID!,
        grant.parentFile,
        model,
        instance,
      );
    requireOk(row, "No matching projection");
    const task = JSON.parse(String(row.task)),
      child = JSON.parse(String(row.child));
    if (projectName) requireOk((child.worktreePath ?? join(homedir(), "projects", projectName)) === process.cwd(),
      "Project checkout changed.");
    const key = grant.presentation ? taskKey(grant.request, grant.presentation.snapshotHash) : grant.request;
    const selected = (choice: any) =>
      choice?.instanceId === instance &&
      choice.model === model &&
      choice.options?.find((option: any) => option.id === "thinking")?.value === grant.effort;
    requireOk(
      task.origin === "app_owned" &&
        task.createdBy === "agent" &&
        task.runId === row.runId &&
        task.parentNodeId === row.root &&
        selected(task.modelSelection) &&
        selected(child.modelSelection) &&
        task.driver === "pi" &&
        task.id === grant.taskId &&
        task.threadId === grant.thread &&
        task.childThreadId === grant.childThreadId &&
        task.providerInstanceId === instance &&
        task.model === model &&
        task.prompt === grant.prompt &&
        (!grant.role || [task.assignment, child.lineage.assignment].every(a =>
          a?.role === grant.role && a.workType === grant.workType)) &&
        child.lineage?.parentThreadId === grant.thread &&
        child.lineage.relationshipToParent === "subagent" &&
        child.forkedFrom?.nodeId === task.id &&
        child.id === grant.childThreadId &&
        (!grant.presentation || task.title === grant.presentation.title) &&
        task.id.endsWith(encodeURIComponent(":delegate-task:" + key)) &&
        task.completionWake === "always",
      "Mismatched task projection",
    );
    if (notification !== undefined) {
      // Unlike explicit acceptance, an automatic delivery has no tool preflight.
      if (projectName) requireOk(trustedWorkspace(process.cwd(), grant.parentFile));
      const delivered = db
        .prepare(`SELECT m.message_id FROM orchestration_v2_projection_messages m
        JOIN orchestration_v2_projection_runs r ON r.run_id=m.run_id AND r.thread_id=m.thread_id
        WHERE m.thread_id=? AND r.status='running' AND m.role='user'
          AND json_extract(m.payload_json,'$.creationSource')='server'
          AND json_extract(m.payload_json,'$.delegatedCompletion.parentRunId')=?
          AND ? IN (SELECT value FROM json_each(m.payload_json,'$.delegatedCompletion.taskIds'))
          AND json_extract(m.payload_json,'$.text')=?`)
        .get(grant.thread, task.runId, task.id, notification);
      requireOk(delivered);
    }
    // A busy parent's delivery can be marked delivered before Pi consumes
    // the queued message. Stop then interrupts its run, not the origin run.
    const stopped =
      row.disposition === "stopped" ||
      !!row.lostWake ||
      task.completionDelivery?.state === "disposed" ||
      row.parentStatus === "interrupted" ||
      task.status === "interrupted";
    // An automatic restart continuation can mark the task completed even
    // when the run that wrote the receipt was cancelled. It never inherits it.
    return {
      runId: String(row.runId),
      status: task.status as string,
      stopped,
      queued: !!row.queued,
      childStatus: row.childStatus,
      childSessionFile: row.childSessionFile,
      open:
        !stopped &&
        (row.disposition === "open" ||
          (row.disposition === null &&
            task.status === "running" &&
            (row.parentStatus === "running" || row.parentStatus === "completed"))),
    };
  } finally {
    db.close();
  }
}
