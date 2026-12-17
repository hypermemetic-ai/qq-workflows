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
* The full-access primary retains T3 thread reading, private sign-in,
  PR creation, reading, linking, watching and merging, and CI logs and
  reruns. The [registration filter](t3-controls.ts) exposes only those
  controls. Workers receive none of them. Only execution controls can
  make nested calls for capabilities, async dispatch, steering the bound
  child and cancelling its task. The role split
  governs tool calls, not operating-system access in a full-access session.

## Rollback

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
