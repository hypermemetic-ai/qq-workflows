# T3 registration on infer1

Use the [installed Pi runtime and shared Codex route](RUNTIME.md). Register from
the main Workflows checkout after landing. Keep the same launcher path across
updates. No provider switch, restart, account transfer or thread creation is
part of registration.

```sh
cd ~/projects/qq-workflows
node tools/pi/host.mjs plan
~/.local/bin/qq-job -- node tools/pi/host.mjs install
~/.local/bin/qq-job -- node tools/pi/host.mjs verify
```

The [helper](host.mjs) targets the local user's running T3. It uses T3's
headless session CLI with a two-minute lifetime, requests
`orchestration:read` for discovery and adds `providers:manage` for changes.
It revokes that temporary session on exit. The token stays in memory.
The T3 protocol 2 `server.updateSettings` operation creates a single
`piWorkflows` instance and refuses an existing ID. The launcher supplies
Pi defaults. Leave the T3 launch arguments empty. A timeout or discovery
failure after creation may leave the instance registered. Verify before retrying.

Fresh registrations start at **xhigh, standard service**. The launcher discards
`QQ_PI_PRIORITY` on older registrations; `verify` and `remove-drained` also
recognize the exact earlier entry. Do not edit a live instance to remove this
flag: T3 would retire its running processes. After deploying the launcher, let
old sessions drain and reopen them to replace their in-memory request hooks.

## First use

* In the Workflows project select **Pi Workflows**, model
  `openai-codex/gpt-6.3-astra`, Thinking **Extra High**. Select the exact
  model even though the launcher defaults to it. Keep the existing runtime
  permissions. T3 lists this provider across projects. The launcher checks
  the project, local checkout, thread metadata, selected model and T3 bridge
  before starting a real session.
* A successful verify establishes discovery and default effort. It cannot
  establish model access or service tier on the wire. Start with an authorized
  read check from this project. Confirm one actual answer, tool restrictions
  and restoration of the same native Pi session before entrusting work.
  A restricted child does not test the full-access primary's controls.
* To keep an existing conversation, finish active turns and background work.
  Leave a concise account of the decision, latest correction, unresolved test
  and private record pointer. In the phone composer select Pi Workflows
  as above and send the next message in that conversation. Do not use
  `/clear`. A [provider handoff](https://github.com/pingdotgg/t3code/blob/main/docs/user/portable-handoffs.md)
  transfers selected text up to 64,000 serialized bytes, including recent
  conversation when it fits. Check omitted decisions with `t3_thread_read`.
  Reopen attachments as needed and check outstanding work. Native fork
  state and approvals do not transfer. After restart, verify the Pi session
  file and check any interrupted work before repeating it.
* The Workflows primary retains T3 thread reading, private sign-in,
  PR creation, reading, linking, watching and merging, and CI logs and
  reruns. The [registration filter](t3-controls.ts) exposes only those
  controls. Workers receive none of them. Only execution controls can
  make nested calls for capabilities, async dispatch, steering the bound
  child and cancelling its task. The role split
  governs tool calls, not operating-system access in a full-access session.

## Existing project conversation on Pi Workflows

The shared route needs no new provider, project override or `piProjects`
entry. From the installed canonical checkout, this **read-only** plan checks
an existing registered lead without changing T3, writing a launch record,
starting Pi or consulting an advisor:

```sh
node tools/pi/host.mjs plan --shared "$name" "$project" "$thread" "$effort"
```

`eligible` describes routing only, not permission to switch or publish. The
existing private seat must reference the canonical project in its registered
sources or methods. It must have a unique full-access primary and original
Codex journal, matching completed Astra selection, checked guidance,
private review and a verified Git checkout. A dedicated registration, project
disable, missing or ambiguous identity, fork, excluded project or different
checkout fails closed. No title matching or fallback to Workflows.

T3 can omit the shared provider's default Thinking option. Only the exact
shared Astra **primary** may use that omission for **xhigh**, with a matching
completed Codex selection and a matching current run at launch. **High**
requires an explicit matching option. Workers still require an explicit
signed selection. Pi can restore local defaults on `set_model`; the verified
lead reapplies the pinned effort before its prompt, without writing settings.
A different model or effort on the serialized request stops before transport.
Immediately before each send, including a retry after a 401, shared leads
and workers must still have the registered checkout, a strong current
journal binding and a matching active run.

Only a selected primary's first launch records a private continuity pin in
`projects/bindings/<thread hash>` under Pi's data root. It binds the project,
checkout, effort and instructions; it does not grant access. Session files,
requests and traces use the project namespace. Reconcile a changed pin;
never delete it to force a resume. Workers also require the signed parent
snapshot and matching T3 delegation. They get neither lead-only passages
nor the lead's history, review or messaging tools. Project leads do not
receive Workflows' private programme, case or publication tools.

Shared Git is status-only unless the registered project's sole ordinary
origin matches `https://github.com/hypermemetic-ai/<name>.git`. Before
activation verify [topic delivery](#shared-topic-delivery) separately from
routing. No direct-main grant, general push or worker publication.

After those checks and authorization, drain pending work and recheck the
current selection and latest input. In the **existing thread's composer**
select **Pi Workflows** → `openai-codex/gpt-6.3-astra` and the same Thinking
level. Keep permissions unchanged. Send the next genuine message there;
never create, fork or clear a thread. Follow the continuity checks below.
To return, drain work again and select the original **Codex** model, effort
and service tier in that composer. Verify the original native ID on the
next turn; keep both journals. This does not undo work. No automated switch
or rollback: the host does not enforce a prior-selection precondition.

## Dedicated project registration (rehearsed, not activated)

From the canonical checkout, supply the checkout basename, exact T3 project
and lead thread IDs and current Astra effort (`high` or `xhigh`). The plan
reads local metadata, settings and registered sources only. It needs neither
T3 login nor Codex credentials and does not launch Pi or modify settings.

```sh
node tools/pi/host.mjs plan --project "$name" "$project" "$thread" "$effort"
```

Check the reported instance, effort and pin against the intended seat and
reviewed guidance. **Stop** unless both of these are already true:

* `enrolled`: matching status-only `architectProfile.piProjects[threadId]`
  (`name`, `projectId`) with registered instructions and private review.
  No `directMain` or `mainOrigin`. The helper never writes the registry.
* `scoped`: only this project's T3 provider override enables the exact
  `piProject-<name>` ID. The instance itself must be **machine-disabled**.
  T3 0.1.16 can probe that combination. It cannot conditionally reserve
  the switch: a project settings patch replaces the whole override entry,
  including intervening edits. Never copy settings back or enable globally.

Only for an authorized, reserved ID with no concurrent setup, use the
reviewed plan pin. `install` creates just that ID via T3, or verifies an
exact match. It refuses a missing but referenced ID. `verify` checks the
binding and discovery. Neither operation switches a thread or grants Git
access. Reconcile any changed state or uncertain result before proceeding.

```sh
~/.local/bin/qq-job -- node tools/pi/host.mjs install --project "$name" "$project" "$thread" "$effort" "$pin"
~/.local/bin/qq-job -- node tools/pi/host.mjs verify --project "$name" "$project" "$thread" "$effort" "$pin"
```

**Project rollback:** `remove-drained --project` takes the same arguments.
It reports absence or refuses removal. T3 has no conditional delete tied to
an unchanged entry and drained consumers. A prior read is not a lock.
Retain the registration and journals for resumption. Reversing a handoff
is a separate operation below. Do not use the Workflows removal command.

The launcher checks `QQ_PI_PROJECT_PIN` against the seat, effort, passages,
methods, standing instructions and skills at launch. A changed binding
requires reconciliation, not an in-place update. The instance supplies
`QQ_PI_PROJECT_NAME=<name>`, `QQ_PI_PROJECT_ID`, `QQ_PI_WORKSPACE=1` and
`QQ_PI_EFFORT` matching the selected thinking level. Only the registered
full-access lead and its signed execution may run, at the T3 project's
canonical `~/projects/<name>` checkout or its exact projected Git worktree.
A linked seat is status-only. Its pin also covers the physical checkout and
reciprocal Git links under that canonical repository, not a branch name or
commit. Moving, replacing or repairing the links requires a new plan. Do not
move edits, recreate the branch or load guidance from the linked tree.
Canonical pins are unchanged. No fork import or restricted-role fallback.
Project and worker tools, advice and mail (including discovery) recheck the
exclusive project override. The provider entry alone is not authority.
Under the Pi data root, `projects/<project hash>/`
separates routed state and requests, with sessions per T3 thread. The Codex
route and refresh owner are unchanged. This separates tools, journals and
receipts, **not** OS access for trusted full-access execution.

The launch pin covers the standing instructions, [lead instructions](LEAD.md),
[project profile](PROJECT.md), skills and registered passages and methods.
Check these against the project's requirements before registration. A
source change requires a matching pin before the next launch. Do not rely on automatic
AGENTS or CLAUDE file discovery: it includes ancestors and overrides even
with `--no-approve`, so the pilot disables it. Register required excerpts
explicitly. The lead can look up owner approval and, for an OpenSpec tree,
the vendored skills by name. A signed worker loads its own shared passages,
not the lead's private instructions or raw skill and history tool exchanges.
No local Pi packages, Workflows private history or issue reports. Registered
leads get [private Pi messages](EXECUTION.md#private-messages), not general
T3 messaging. A new Pi process loads before T3 knows its journal. Mail binds
at prompt time, only with a matching strong journal. One execution at a time.

### Reversible handoff rehearsal

`python3 -IB tools/pi/test-worktree.py` under `qq-job` checks linked and
canonical seats on dedicated and shared routes with disposable Git branches,
synthetic T3 projections and an actual Pi journal. It exercises launcher
arguments, advice binding, mail eligibility, scoped history reads, signed
dispatch, a worker read, server notification and acceptance. A fresh shared
seat launched with umask 022 runs a state-only Pi RPC. A separate isolated
RPC fixture recovers a failed first launch, resumes the same journal with
conflicting local defaults and checks serialized requests against a fake
endpoint. It withdraws the seat before a prompt and during a 401, and
changes the run and journal after startup. The SDK fixture uses the actual
controls, local Git and a synthetic T3 forge. Node denies network,
subprocesses and addons; the Python parent supplies the Git and
control operations. This does **not** exercise a host switch, the host's
handoff text, live forge or consultation.

Run `python3 -IB tools/pi/test-background/run.py --project-host` under
`qq-job` (also with `--high`). This status-only test uses installed T3/Pi,
real settings RPCs, provider selection and execution in a disposable home.
It alone controls the fixture's overrides and removes an unused instance
unconditionally there. A running Workflows process and journal must survive
registration and removal. Codex, model replies and advisor responses are
scripted; no live migration or safe concurrent removal is demonstrated.

1. Drain turns, children, reviews, pending decisions and notifications.
   Retain the original T3 thread ID and native Codex ID, model, effort,
   permissions and source records. Never clear or replace the conversation.
2. In that thread select the project instance and the same Astra effort
   (`thread.model-selection.set`, `thinking` for Pi, `reasoningEffort`
   for Codex). Send the next turn. Record Pi's **new** native session path.
   Check the actual request for the current prompt, historical role labels,
   latest correction, outstanding question and tool boundaries.
3. Reopen a missing decision by `itemId` with `t3_thread_read`. Even the
   omission list is partial. Without the ID, start at `afterPosition: -1`;
   while `hasMore`, pass `nextPosition` as `afterPosition`, even across
   empty filtered pages. Read the matching ID in slices with `textOffset`
   set to `nextTextOffset` until null. Only local messages and commands in
   this thread are returned. Check provenance and later corrections; a tool
   quote is not a decision. Stop if evidence is missing. Don't import logs.
4. After an ordinary restart, verify the same Pi path, registered rules,
   selected model/effort and a corrected, checked execution. After draining,
   switch back to the original Codex selection. Check that the same native
   ID receives the intervening delta, not a fresh start. Switching back to
   Pi must reuse its path and retain access to the original item. Stop on
   any mismatch. Keep both providers and journals; this is not an undo for
   workspace changes or a transfer of native state, attachments or approvals.

### Review and delivery are separate

CGX uses pull requests. Direct-main authority stays off. Before a handoff,
separately verify the architect can publish a branch and handle the PR
through checks, review and merge under repository rules without owner work.
Registration does not supply or test that path.

For dedicated instances, `architectProfile.piProjects[threadId]` in the private
workflow registry with matching `projectId`, `name` and registered seat enables
`review`. The shared route uses the existing registration and launch pin.
The tool calls the existing private Astra high advisor with the seat’s draft
checks and owner history, even without a Git change. The lead consults
before each owner reply, question or update, including verbatim changed
faces and prompts for CGX, checks final edits and decides. Use `finish`
at completion. The harness checks the active seat, route and run, not
whether the lead supplied every word or agreed. No reply interception,
automatic patch forwarding, Git vote or routine Workflows consultation.

### Shared topic delivery

Start at the current `origin/main` with a clean index and tracked files, on
`main` tracking `origin/main` or an unpublished `t3/<topic>`. The physical
branch counts, not T3's thread label. The writer stages and checks the
intended paths without publishing. The signed result pins the original
branch, repository, base, untracked names and staged objects. The lead
accepts it, then calls `git` with `action: commit`, exact `paths` and
`subject`. On main this creates `t3/pi-<request>` at the pinned base.
The same path and object bounds as below apply. The control never runs
`git add` or cleans untracked files.

`pull_request_create` with title and body publishes the recorded commit to
that topic, verifies its upstream, then asks T3 to create and link the PR
with explicit head and base. Alternate Git push and GitHub destinations are
refused. Read by number and check the change, checks and reviews. The lead
can use `ci_logs`, `watch_pull_request` and `unwatch_pull_request` by number.
Only a server monitor stamp for the approved head can carry its merge past
a watch wake. It grants no new work. Read again after the wake.

The lead calls `pull_request_merge` alone with the PR number and exact
`expectedHeadSha`. Pi binds the signed repository, number, head SHA, head
branch and base branch to T3's `pull_request_merge_checked_v1`. Only this
versioned operation may submit the shared topic. It must check fresh PR
state, branches, CI, review and unresolved threads; a cached detail, list or
watch wake cannot authorize a merge. GitHub pins the head, not the other
preflight conditions. Keep forge protections in place.

The [approval rules](EXECUTION.md) still apply. On T3 `606a112d63` the
checked operation is absent. Keep the existing provider until support is
verified. A signed local hold for missing host support or pending checks
reserves no submission. After host upgrade or a checks wake, read the
matching PR again and revalidate everything. Never repeat a submission
or uncertain outcome, even if the response is lost.

After a confirmed merge, a deleted upstream can make status fail. Have one
execution confirm the remote topic is gone, tracked files and index are clean,
and `HEAD` is the merged topic. Fetch `origin` with the explicit refspec
`refs/heads/main:refs/remotes/origin/main` and verify the fetched tree matches
that topic. Use `git switch --no-overwrite-ignore main` and
`git merge --ff-only --no-overwrite-ignore origin/main`. Verify `main` tracks
and equals `origin/main` and unrelated files are intact. Stop on mismatch;
never reset, clean or force a switch. Start the next change with a new writer.

### Existing direct-delivery fixture (not CGX policy)

Git defaults to status only. **Only after explicit direct-main authority**,
register `directMain: true` and `mainOrigin` (sole fetch and push URL) on
that seat. Neither a matching URL nor past pushes grant permission. Begin
with a clean index. The signed execution pins authority, HEAD and the staged
delta. After acceptance, `git` action `commit` requires exact paths and a
one-line subject. The guard compares Git object IDs, modes and paths, not
patch text (up to 64 ordinary text paths, 16 MiB of distinct old/new blobs).
It commits that tree with normal hooks and records the verified local commit
in the existing signed handoff. The separate `push` action takes only that
commit ID, checks current authority and both refs, pushes normally from the
expected parent and verifies remote main. No worker publication or PR path.

On rejection or lost response, reconcile first. An explicit `push` of the
same commit in the same accepted run checks for already-landed work before
sending. No automatic retry. On divergence, Stop, changed input, missing
commit evidence or a new run, stop for authorized reconciliation. Git hooks,
concurrent changes and in-flight network operations are not transactional.
Never infer rollback, recommit, reset or force.

The separate `--project` regression exercises this opt-in path with real
advisor code, scripted replies, a synthetic inbox and a local bare remote.

## Workflows rollback

Choose Codex for new work, then drain Pi turns. Keep the named instance if
any conversation still needs to resume through it. Once drained, with no
concurrent settings edit, run the following from the main checkout.

```sh
~/.local/bin/qq-job -- node tools/pi/host.mjs remove-drained
```

This command assumes the operator has checked the drain. It compares the
registered entry, then requests removal of that ID alone. T3 clears any
project switches for the removed ID. It has no conditional delete operation.
The Pi files and Codex sign-ins remain in place.

Verified with T3 Code 0.1.16-qq.1 and Pi 1.10.0. Recheck the registration
protocol, model inventory and [launch boundary](RUNTIME.md#launch-boundary)
on upgrades.
