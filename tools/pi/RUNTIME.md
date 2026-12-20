# Pi on infer1

Run `tools/pi/install.sh` from the trusted checkout. It installs the locked
[Pi](https://pi.dev/) package and dependencies with lifecycle scripts disabled
in `~/.local/share/qq-workflows/pi/runtime/1.10.0`. The installer checks the
lockfile and CLI version on reuse. A version change needs a new directory,
lockfile, launcher path and compatibility check. Leave any in-use version alone.

## Identity

Workflows Pi uses **the same Codex sign-in and route as T3’s `codex` instance**.
Do not log in through Pi. The [adapter](codex-route.py) loads infer1’s installed
`~/.local/bin/codex-route` as a library. Every inference resolves `current()`
from the committed T3 settings, including a manual pin with the timer off.
Changes apply on the next request in an open or resumed chat and its workers.
An in-flight request stays on its original account. No timer, usage probe,
account ranking, grant switch or shared Codex process is started or stopped.
An excluded, unknown, disabled or unusable route has no fallback.

The router supplies `tokens()`, `REFRESH_BEFORE`, its own lock and `refresh()`.
Only its Codex app-server may rotate credentials. On HTTP 401 the adapter
asks that same owner and retries once only with a replacement token for the
same account. An expired or rejected token that could not be replaced fails
closed, including during a competing refresh. Fix the shared route, not Pi.

The [provider](codex-route.ts) retains Pi's catalog and Responses serializer.
It uses SSE so every request authenticates separately, not a cached WebSocket.
Only the transport receives the short-lived access material via a private
socket. It is never put in the model registry, command line or environment.
Only the built-in HTTPS Codex Responses URL is allowed, without redirects.
The launcher's `routed/` profile allows Pi's empty `{}` storage file but no
credentials or model overrides. The old `agent/auth.json` is neither used nor
changed. The `agent/sessions/` location is unchanged. After landing, launch
a fresh Pi runtime on the existing conversation to load this extension once.

From the Workflows checkout check route metadata without reading or refreshing
tokens. `api_key` denotes Pi's ambient auth interface, not an API grant.

```sh
tools/pi/pi-architect auth check --provider openai-codex --json --no-refresh
```

After router or Pi upgrades run `python3 -IB tools/pi/test-background/run.py --route`
under `qq-job` (add `--high` to test high rather than xhigh). This exercises the
installed selector with relocated synthetic homes, a fake Codex refresh endpoint
and a loopback inference server in disposable T3/Pi. It checks serialized requests
on a fresh launch and after resuming through an older registration. It does not
test live auth.

`openai-codex/gpt-6.3-astra` starts at xhigh. `QQ_PI_EFFORT` and T3’s RPC
selection control thinking effort, not speed.

## Fork cache affinity

Pi 1.10 sets `session-id` from its native session **after** payload hooks.
Changing just `prompt_cache_key` leaves a different affinity header. Follow
[Codex's ephemeral fork contract](https://github.com/openai/codex/blob/rust-v0.177.1/codex-rs/core/tests/suite/prompt_cache_key.rs#L194-L256):
`prompt_cache_key` and the Responses [`session-id` affinity header](https://github.com/openai/codex/blob/rust-v0.177.1/codex-rs/core/src/client.rs#L808-L839)
use the signed parent's Pi ID. The child's Pi ID stays in `thread-id`,
`x-client-request-id` and turn metadata. Each process authenticates through
the same selector. No credentials, server state or sockets pass between them.

Only a [verified shared prefix](EXECUTION.md#workflows-shared-prefix) carries
the non-serializable marker on its input array. The route checks Pi's own
key and generated headers before applying the pair, including on 401 retry.
An unmarked request never changes affinity. A conflicting identity on a marked
request stops before transmission. The first completed fork response records
a signed child session binding and raw cached-token count (null if absent)
in the existing private request directory. A parent already producing signed
prefix witnesses needs no reload for new workers to use this route.

After the parent loads the measurement hooks, a [first-fork candidate](EXECUTION.md#workflows-shared-prefix)
also compares the final SDK input prefix, request settings (excluding child
identity metadata) and outbound `session-id` and routing hint. The signed
snapshot carries one hash; the child records only the comparison and depth
estimates alongside the count. No extra inference, payload logs or account
reads. This cannot observe server-side changes or identify a cache source.
`bash tools/pi/test-execution.sh fork` checks final compressed HTTP bodies
and headers offline, including a deliberately changed prefix after the
original check. Use `work_history` for live observations.

## Workflows compaction pilot (off by default)

[precompute.ts](precompute.ts) recognizes only the verified Workflows root’s
project/thread digest, persistent full-access RPC session and pinned Astra xhigh
model. It does not enroll a family, a project, a fork or a worker. After landing,
use a fresh runtime **on the same conversation**. For an authorized baseline,
create `~/.local/state/qq-workflows/pi-precompute/` (0700) and an owner-only
regular file `mode` (0600) containing `measure` before starting that runtime.
This observes ordinary automatic threshold cuts only. No extra inference.

`cuts.json` (0600, atomic, last 12 cuts) holds numbers only. `growth` contains
up to eight active `[elapsed ms, estimated context tokens, first text or completed
tool call ms from turn start]` samples. `nativeMs` sums successful native streams
matched by compaction signal, `cutMs` includes the whole hook-to-save interval,
`replyMs` runs from that hook to the next text/tool response in the activity.
`-1` means unavailable. Check `started`, `ready`, `hit`, `waste`, `prepareMs`
and `tail` alongside these times. A hit is not evidence of a provider cache hit.

Only after reviewing the baseline, set `mode` to `pilot` to permit a single
attempt per cut interval. The last three comparable native timings provide the
median required lead; two increasing active growth intervals predict the last
turn start that still allows it. No estimate, no attempt. The immutable native
summary request uses the selected route without refresh, retries or 401 recovery.
The original foreground history stays intact. Only a ready exact prefix can
replace the native request at threshold; the retained tail, including all later
turns, must fit twice the configured keep budget and leave room for the summary
and system prompt. Slow, stale or failed work never holds up a cut.

Return to `measure` or remove `mode` to disable preparation. The extension
rechecks before launch and adoption; use a fresh runtime for a fully uninstrumented
session. Leave the file-list compatibility hook installed: Pi 1.10.0 skips hook
metadata on the next cut, including after restart. Recheck this behavior and
the pinned private `prepareCompaction` import before upgrading Pi. Run
`qq-job -- tools/pi/test-precompute.sh` on Node 26 with network, child and addon
permissions denied; it uses disposable data and scripted delays, not live auth.

## Service tier

Standard is the default at either effort. On infer1 the owner-local
`~/.local/bin/codex-speed fast|standard|show` controls just the authorized
Workflows conversation and its workers. It is not a model tool or a global
router switch. `show` reports the saved choice, not service delivered.

The Workflows turn hook requests `service_tier: priority` only for an empty,
owner-only 0600 marker in `~/.local/state/codex-route/pi-fast/` (0700), keyed
by SHA-256 of the UTF-8 project ID, a NUL and the parent T3 thread ID. Otherwise
it removes the tier, including on old `QQ_PI_PRIORITY=1` registrations.
The hook checks on every turn, without changing sign-in or effort. It does
not rewrite requests in flight or native summaries outside the turn hook.
Processes loaded before this hook need a natural release and resume.

For a selected Fast request, Pi sends the same
`x-codex-routing-hint: model=gpt-6.3-astra;tier=priority` as
[native Codex HTTP](https://github.com/openai/codex/blob/rust-v0.177.1/codex-rs/core/src/client.rs#L2248-L2256).
The route derives the hint from the final payload. A 401 retry keeps that
pair even if the preference changes in flight. Standard requests stay
unchanged. `--route` checks both values on the compressed requests from
the architect and worker, including a switch during a retry.

For completed Fast requests only, the route keeps `last-architect.json` and
`last-worker.json` in the same private `pi-fast/` directory (0600, one latest
observation per role). Match `at` and `actor` to the run: hash the project ID,
a NUL and the **actual** T3 thread ID, including the child's own ID for a worker.
`requested` comes from the final payload; `reported` is the raw `response.completed`
tier (`priority`, `default`, or `unknown`), not Pi's pricing interpretation.
Standard requests do not update these files. With ChatGPT sign-in, Fast
is routed on the server. [A Codex contributor explains](https://github.com/openai/codex/issues/14204#issuecomment-4033184620)
why `default` cannot establish a downgrade. Treat these records as a check
of the requested setting and the raw reply. Delivery of priority service
cannot be verified from that field alone.

## Launch boundary

[pi-architect](pi-architect) is the T3 binary for the named Workflows
instance. It handles discovery separately, disables automatic network
updates, pins the private agent directory, and discards inherited Pi and
OpenAI settings. Offline mode still allows inference. T3 supplies its
own permission extension. Model calls begin with built-ins disabled.
The [execution profile](EXECUTION.md) selects tools by role.

The launcher checks the T3 thread, project, selected instance and model,
runtime mode, worktree and Git common directory. The T3 Pi bridge supplies
no project ID. Read-only queries check thread and task routing against
T3's current projection. A schema change that breaks the check stops
launch. Recheck invocation patterns and the projection on T3 upgrades.

Full-access leads get the [background controls](background.ts) and
[Git tools](controls.ts). Only a verified, single-use
[handoff](handoff.ts) enables the execution tool set in a full-access Pi
child. Unrelated delegated checks and restricted sessions can only
request inspection of [the execution guide](../../docs/execution.md) and
[the Pi profile](PROFILE.md). These checks narrow tool access within Pi.
They provide no operating-system isolation. Trust only the specified
checkout and extension sources.

Pi keeps shared owner guidance and the Workflows checkout's project context.
Standalone `QQ_NATIVE_T3_START` and `QQ_NATIVE_T3_END` HTML comments mark
native-only instructions within each file. The extension omits these before
recording the shared prompt. The shared owner guidance defines the architect.
Only the lead receives [Pi controls](CONTROLS.md) followed by either
[Workflows controls](PROFILE.md) or [project controls](PROJECT.md).
Reopening a session replaces older instruction sections on the request copy.
It leaves the original journal and existing signed worker snapshots intact.

## Assignment documents

The existing `pi-architect` route supports full-access native T3 sessions on infer1, using the pinned Pi 1.10.0 Astra Responses route. This includes Workflows, dedicated seats and eligible shared project seats. Windows supports discovery probes only. A Pi Workflows provider selection is distinct from a Workflows pilot binding. T3 controls pilot eligibility and delivery. Restricted inspections outside the signed execution route and private issue reports do not participate.

The [extension](instructions.ts) reads [the same private bundle](../instruction-delivery/README.md) from the local T3 home for each foreground request. It checks the active Pi journal, project, role and native domain. A worker also needs its claimed, signed grant. Only the matching role sees the selected documents. Leads see available method names. The extension suppresses exact bodies already present in developer messages. It ignores quoted user text and tool results for that check.

Pi applies forced prompts after its normal context hooks. The extension therefore edits only the outgoing developer message before the audio and shared-prefix hooks. The request copy gets current documents again after a cut or reopen. Document bodies remain outside task openings, journals, shared prefixes, worker snapshots and summary inputs. A model can still quote what it saw. The private bundle must be a regular file owned by the user with no group or other access, symbolic links or additional hard links. Investigation shells mask the file. Full-access tools retain the user's filesystem access.

Enrollment replaces the older registered project passages on the request, including when no rule matches. Include required decisions and safeguards in the private mapping before activation. The launcher still validates and pins the original project registration, source anchors, methods and shared controls. Reconcile changed pins before a switch. Missing or unusable local input leaves the existing profile in place. Do not remove the registered sources while those consumers remain. After landing, let existing Pi processes drain and reopen the same journals to load the extension. Recompiling the mapping takes effect on subsequent requests.

Run these offline checks from the repository root. They use the installed SDK with disposable homes and scripted responses.

```sh
~/.local/bin/qq-job -- bash tools/pi/test-execution.sh offline
~/.local/bin/qq-job -- bash tools/pi/test-execution.sh programme
~/.local/bin/qq-job -- python3 -IB tools/pi/test-worktree.py
```
