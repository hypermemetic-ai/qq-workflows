// Keep Pi's built-in catalog, serializer, cancellation and response stream.
// Only the transport sees an access token. Neither Pi's model registry nor
// its tools, session, credential store or children receive credentials.
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { homedir } from "node:os";
import { join } from "node:path";
import { lazyStream, type ProviderStreams, type StreamOptions } from "@earendil-works/pi-ai";
import { builtinProviders } from "@earendil-works/pi-ai/providers/all";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const helper = join(__dirname, "codex-route.py");
const endpoint = "https://chatgpt.com/backend-api";
const unavailable = "Selected Codex route unavailable. Check codex-route and the selected Codex sign-in.";

type Access = { token: string; account: string; binding: string };

function lookup(mode: "check" | "request", signal?: AbortSignal, rejected?: Access) {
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

async function routed<T extends StreamOptions>(baseUrl: string, options?: T) {
  if (baseUrl !== endpoint) throw new Error(unavailable);
  const access = (await lookup("request", options?.signal))!;
  const fetch: typeof globalThis.fetch = async (url, init) => {
    if (url !== endpoint + "/codex/responses" || init?.method !== "POST") throw new Error(unavailable);
    const send = (auth: Access) => {
      const headers = new Headers(init.headers);
      headers.set("authorization", "Bearer " + auth.token);
      headers.set("chatgpt-account-id", auth.account);
      return globalThis.fetch(url, { ...init, headers, redirect: "error" });
    };
    const response = await send(access);
    if (response.status !== 401) return response;
    await response.body?.cancel();
    const replacement = await lookup("request", init.signal ?? options?.signal, access);
    const retry = await send(replacement!);
    if (retry.status !== 401) return retry;
    await retry.body?.cancel();
    throw new Error(unavailable);
  };
  // A pooled websocket can outlive the identity used to open it. Use one
  // authenticated HTTP request per inference, including on restored sessions.
  return { ...options, apiKey: access.token, transport: "sse" as const, maxRetries: 0, fetch };
}

export default function codexRoute(pi: ExtensionAPI) {
  const builtin = builtinProviders().find((p) => p.id === "openai-codex")!;
  const streams: ProviderStreams = builtin;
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
      return lazyStream(model, async () => streams.stream(model, context, await routed(model.baseUrl, options)), undefined, options?.signal);
    },
    streamSimple(model, context, options) {
      return lazyStream(model, async () => streams.streamSimple(model, context, await routed(model.baseUrl, options)), undefined, options?.signal);
    },
  });
}
