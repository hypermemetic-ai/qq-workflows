// Keep Pi's built-in catalog, serializer, cancellation and response stream.
// Only the transport sees an access token. Neither Pi's model registry nor
// its tools, session, credential store or children receive credentials.
import { spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { renameSync, unlinkSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { lazyStream, type ProviderStreams, type StreamOptions } from "@earendil-works/pi-ai";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { pilotDirectory, precompute } from "./precompute.ts";

const helper = join(__dirname, "codex-route.py");
const endpoint = "https://chatgpt.com/backend-api";
const unavailable = "Selected Codex route unavailable. Check codex-route and the selected Codex sign-in.";

type Access = { token: string; account: string; binding: string };

function lookup(mode: "check" | "request" | "peek", signal?: AbortSignal, rejected?: Access) {
  return new Promise<Access | undefined>((resolve, reject) => {
    const fail = () => reject(new Error(unavailable));
    if (signal?.aborted) return fail();
    const child = spawn("/usr/bin/python3", ["-IB", helper, mode], {
      cwd: homedir(),
      env: { HOME: homedir(), PATH: process.env.PATH, LANG: "C.UTF-8" },
      stdio: ["pipe", "ignore", "ignore", "pipe"],
      timeout: 75000,
    });
    // Don't interrupt Codex while it may be persisting a rotated token.
    // Abort the caller immediately and never submit a cancelled request.
    signal?.addEventListener("abort", fail, { once: true });
    const chunks: Buffer[] = [];
    child.stdio[3]!.on("data", (chunk: Buffer) => chunks.push(chunk)).on("error", fail);
    child.on("error", fail).on("close", (code) => {
      signal?.removeEventListener("abort", fail);
      if (code !== 0 || signal?.aborted) return fail();
      if (mode === "check") return resolve(undefined);
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString()));
      } catch {
        fail();
      }
    });
    const previous = rejected && {
      binding: rejected.binding,
      digest: createHash("sha256").update(rejected.token).digest("hex"),
    };
    child.stdin!.on("error", fail).end(JSON.stringify(previous ?? null));
  });
}

type Fork = { request: string; parent: string; session: string; observe?: (cached: number | null) => void };
type Route = { hint?: string; fork?: Fork & { metadata: string }; measure?: (headers: Headers) => void };

// Non-serializable observer for one first-fork comparison. Bind the last
// SDK payload and the actual SSE routing headers; never retain a prompt,
// authentication material, request body or headers in an observation.
function measure(route: Route, body: Record<string, unknown>) {
  try {
    // Only the child's independently verified per-thread identity differs.
    const {input, client_metadata, ...envelope} = body;
    if (!Array.isArray(input) || (!route.fork && client_metadata != null)) return;
    const marker = Object.getOwnPropertyDescriptor(input, Symbol.for("qq.pi.codex.head"))?.value;
    if (!marker || !Number.isSafeInteger(marker.end) || marker.end < 3 || marker.end >= input.length) return;
    const shape = createHash("sha256").update(JSON.stringify([envelope,input.slice(0,marker.end)])).digest("hex");
    route.measure = headers => {
      const affinity = headers.get("session-id"), hint = headers.get("x-codex-routing-hint");
      marker.observe(createHash("sha256").update(JSON.stringify([shape,affinity,hint])).digest("hex"));
    };
  } catch { /* Never change transmission for an optional measurement. */ }
}
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
const forkConflict = "Codex fork identity mismatch. Stopped before sending.";

// Match final payload and raw completion in the same stream. Pi can substitute
// the requested tier for a reported default when pricing; that's not a receipt.
function requestHooks(route: Route, options?: StreamOptions): Pick<StreamOptions, "onPayload" | "onProviderStreamEvent"> {
  const { QQ_PI_PROJECT_ID: project, T3CODE_THREAD_ID: thread } = process.env;
  const onPayload = options?.onPayload;
  // Pi catches extension hook errors. Check the final serialized request here,
  // outside that boundary, so a settings reset can never silently downgrade it.
  if (process.env.QQ_PI_SHARED_SEAT) return {
    async onPayload(payload, model) {
      const changed = await onPayload?.(payload, model);
      const body = (changed === undefined ? payload : changed) as { model?: string; reasoning?: { effort?: string } };
      const effort = process.env.QQ_PI_EFFORT;
      if ((effort !== "high" && effort !== "xhigh") || body?.model !== "gpt-6.3-astra" || body.reasoning?.effort !== effort)
        throw Error("Pi: shared project effort or model changed. Stopped before sending.");
      return changed;
    },
  };
  if (!project || process.env.QQ_PI_PROJECT_NAME || !onPayload) return {};
  return {
    async onPayload(payload, model) {
      const changed = await onPayload(payload, model);
      const body = (changed === undefined ? payload : changed) as Record<string, unknown>;
      // Match Codex's HTTP routing hint to this payload, including on retry.
      // Don't reread the family switch between serialization and transport.
      route.hint = body?.model === "gpt-6.3-astra" && body.service_tier === "priority"
        ? `model=${body.model};tier=priority` : undefined;
      // Codex rust-v0.177.1 core/tests/suite/prompt_cache_key.rs:
      // ephemeral_fork_shares_cache_routing_but_keeps_session_identity.
      // No inferred affinity from a changed key or caller-supplied metadata.
      const fork: Fork | undefined = Array.isArray(body?.input)
        ? Object.getOwnPropertyDescriptor(body.input, Symbol.for("qq.pi.codex.fork"))?.value : undefined;
      if (!fork) {
        measure(route, body);
        return changed;
      }
      const {session, parent, request} = fork;
      if (!thread || process.env.QQ_PI_WORKSPACE !== "1" || process.env.T3_PI_RUNTIME_MODE !== "full-access" ||
          !request || request !== process.env.QQ_PI_REQUEST || !uuid.test(request) ||
          !uuid.test(session) || !uuid.test(parent) || session === parent || session !== options.sessionId ||
          options.cacheRetention === "none" || body.prompt_cache_key !== session || body.model !== "gpt-6.3-astra" ||
          body.store !== false || body.stream !== true || body.previous_response_id != null ||
          body.conversation != null || body.client_metadata != null) throw new Error(forkConflict);
      const identity = {session_id:session, thread_id:session};
      const metadata = JSON.stringify({...identity, forked_from_thread_id:parent});
      route.fork = {...fork, metadata};
      const outgoing = {...body, prompt_cache_key:parent, client_metadata:{...identity, "x-codex-turn-metadata":metadata}};
      measure(route, outgoing);
      return outgoing;
    },
    onProviderStreamEvent(data, model) {
      const event = data as { type?: string; response?: { service_tier?: unknown;
        usage?: { input_tokens_details?: { cached_tokens?: unknown } } } };
      if (route.fork?.observe && event?.type === "response.completed") {
        const n = event.response?.usage?.input_tokens_details?.cached_tokens;
        try { route.fork.observe(typeof n === "number" && Number.isSafeInteger(n) && n >= 0 ? n : null); }
        catch { /* No optional measurement may interrupt the stream. */ }
      }
      if (thread && route.hint && event?.type === "response.completed") {
        const value = event.response?.service_tier;
        const reported = value === "priority" || value === "default" ? value : "unknown";
        const actor = createHash("sha256").update(`${project}\0${thread}`).digest("hex");
        const role = process.env.QQ_PI_REQUEST ? "worker" : "architect";
        const file = join(homedir(), ".local/state/codex-route/pi-fast", `last-${role}.json`);
        const tmp = `${file}.${randomUUID()}`;
        try {
          const record = { at: new Date().toISOString(), actor, requested: "priority", reported };
          writeFileSync(tmp, JSON.stringify(record) + "\n", { mode: 0o600, flag: "wx" });
          renameSync(tmp, file);
        } catch {
          try { unlinkSync(tmp); } catch { /* Observations must not fail inference. */ }
        }
      }
      return options?.onProviderStreamEvent?.(data, model);
    },
  };
}

async function routed<T extends StreamOptions>(baseUrl: string, options?: T, peek = false, shared?: (id?:string) => boolean) {
  if (baseUrl !== endpoint) throw new Error(unavailable);
  const access = (await lookup(peek ? "peek" : "request", options?.signal))!;
  const route: Route = {};
  const fetch: typeof globalThis.fetch = async (url, init) => {
    if (url !== endpoint + "/codex/responses" || init?.method !== "POST") throw new Error(unavailable);
    const send = (auth: Access) => {
      const headers = new Headers(init.headers);
      headers.set("authorization", "Bearer " + auth.token);
      headers.set("chatgpt-account-id", auth.account);
      if (route.hint) headers.set("x-codex-routing-hint", route.hint);
      if (route.fork) {
        // Pi generates these headers from its native session *after* onPayload.
        // ChatGPT keys affinity on session-id, not just prompt_cache_key.
        const {session, parent, metadata} = route.fork;
        if (headers.get("session-id") !== session || headers.get("x-client-request-id") !== session ||
            ["session_id", "thread-id", "thread_id", "conversation-id", "conversation_id",
             "x-codex-parent-thread-id", "x-codex-turn-metadata", "x-codex-turn-state"].some(k => headers.has(k)))
          throw new Error(forkConflict);
        headers.set("session-id", parent);
        headers.set("thread-id", session);
        headers.set("x-codex-turn-metadata", metadata);
      }
      try { route.measure?.(headers); } catch { /* observations only */ }
      // Recheck after all hooks and credential waits, including a 401 retry.
      if (shared && !shared(options?.sessionId))
        throw Error("Pi: shared project binding changed. Stopped before sending.");
      return globalThis.fetch(url, { ...init, headers, redirect: "error" });
    };
    const response = await send(access);
    if (response.status !== 401) return response;
    await response.body?.cancel();
    if (peek) throw new Error(unavailable);
    const replacement = await lookup("request", init.signal ?? options?.signal, access);
    const retry = await send(replacement!);
    if (retry.status !== 401) return retry;
    await retry.body?.cancel();
    throw new Error(unavailable);
  };
  // A pooled websocket can outlive the identity used to open it. Use one
  // authenticated HTTP request per inference, including on restored sessions.
  return { ...options, ...(!peek && requestHooks(route, options)), apiKey: access.token, transport: "sse" as const, maxRetries: 0, fetch };
}

export default function codexRoute(pi: ExtensionAPI) {
  const builtin = builtinProviders().find((p) => p.id === "openai-codex")!;
  const streams: ProviderStreams = builtin;
  const dir = pilotDirectory();
  const observe = dir ? precompute(pi, dir) : undefined;
  let current: ((id?:string) => boolean) | undefined;
  const shared = process.env.QQ_PI_SHARED_SEAT ? (id?:string) => current?.(id) === true : undefined;
  if (shared) {
    pi.on("session_start", async (_, ctx) => {
      const { trustedWorkspace } = await import("./execution.ts");
      current = id => (id === undefined || id === ctx.sessionManager.getSessionId()) &&
        trustedWorkspace(ctx.cwd, ctx.sessionManager.getSessionFile(), true);
    });
    pi.on("session_shutdown", () => { current = undefined; });
  }
  pi.registerProvider({
    ...builtin,
    auth: {
      apiKey: {
        name: "Codex router",
        async check({ signal }) {
          try {
            await lookup("check", signal);
            return { type: "api_key", source: "Codex router" };
          } catch {
            return undefined;
          }
        },
        async resolve() {
          return { auth: { headers: {} }, source: "Codex router" };
        },
      },
    },
    stream(model, context, options) {
      return lazyStream(model, async () => streams.stream(model, context, await routed(model.baseUrl, options, false, shared)), undefined, options?.signal);
    },
    streamSimple(model, context, options) {
      const probe = observe?.(options?.signal);
      const stream = lazyStream(model, async () => {
        // Both the private model copy and the active slot must agree. An old
        // router rejects the wrapped endpoint before any credential lookup.
        const peek = model.baseUrl === "qq-no-refresh:" + endpoint;
        if (peek !== !!probe?.peek) throw new Error(unavailable);
        const target = peek ? {...model, baseUrl: endpoint} : model;
        return streams.streamSimple(target, context, await routed(target.baseUrl, options, peek, shared));
      }, undefined, options?.signal);
      const finish = probe?.finish;
      if (finish) void stream.result().then(result => finish(result.stopReason === "stop"), () => finish(false));
      return stream;
    },
  });
}
