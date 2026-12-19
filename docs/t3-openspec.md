# Claude architect in T3 Code

This page covers the installed profile. For ordinary native Codex work in this repository use [design and execution](execution.md). The commit identifies the discussion and work.

New leads, workers and reviewers default to `gpt-6.3-astra` on `codex`. A fresh reviewer starts with independent context. The global instructions set effort and any exceptions.

The two deployed profiles use Astra for Logic and Infra, with no Fable delegation grants. For an authorized routed Fable lead elsewhere, the host's private workflow registry can map its T3 thread ID to its project ID in `architectProfile.routedFableDelegates`. The Claude hook checks the active parent session, project and selected model before allowing an explicit `claude-fable-5-2` target on `claudeAgent`. Astra remains available unless the granted thread ID also appears in the `architectProfile.routedFableOnly` list. The list alone grants no access. Omitted targets and direct Claude routes remain blocked.
The architect works with the engineer as [the profile instruction](t3-architect-instructions.md)
says. When the engineer asks to be grilled, it follows the byte-original, pinned
Matt Pocock grilling instructions: whole-frontier rounds, recommended answers,
delegated fact-finding and engineer confirmation. See the
[architect skill](../skills/t3-openspec-architect/SKILL.md) for the parent
and delegate roles.

The workflow registry’s optional `architectProfile.delegation` passage points to the global model and effort lines. Existing T3 parents get a changed passage on their next prompt and again on resume or compaction. This includes ordinary Codex leads without a project reminder.

## Astra writes every Fable and Opus reply

On every turn with an existing Opus or Fable architect, including
questions and short acknowledgments, the parent pipes its draft to the skill’s
[reply helper](../skills/t3-openspec-architect/scripts/astra_reply.py).
The helper runs the configured Codex executable with `gpt-6.3-astra` at high
reasoning effort, signed in as the account of T3's `codex` provider, so moving
that provider to another account moves the writer too. A JSON list in
`<T3 home>/astra-reply/command.json` replaces that executable with an
owner-local program taking the same `exec` arguments, such as a bridge to an
API grant. The file stays in force through later account changes until it is
removed, so a routing change checks it on every host that runs architects.
Each parent conversation gets its own saved Codex session.
The helper reads mobile and web messages from the parent’s T3 history. It pairs each T3 question response with the original question and marks the missing sender identity. It supplies recent originals, recalls earlier excerpts relevant to the draft and sends new words on subsequent calls. Heavy worker traffic does not displace that history. A changed history or a long accumulation of architect drafts starts a fresh context. If the history is temporarily unavailable the writer gets that limitation explicitly.

Use the T3 thread tool for peer messages. The CLI can consume a pending question. If this happens, match the sender’s receipt to the resolved request and tell the lead which choice remains open. Keep the original conversation intact. On the receiving host, `workflow-support/peer-answers.json` under the T3 home maps the exact server message ID to `thread` (recipient ID), `sender` (verified peer ID) and `sha256` (UTF-8 digest of the recovered answer). Only a matching record excludes that reply from the writer’s history and owner notes. A correction starts a new writing session.

## Start a conversation

Start with the problem or an example in ordinary conversation. The architect maintains the plan for delegation as the direction becomes clear. A request to explore an idea stays exploratory. Agreement to do the work covers ordinary implementation and delegation within scope.

Research agents return evidence without project edits. Implementation agents
receive the context, ownership and acceptance criteria for their tasks. They
edit, test, fix and commit their assignments. The architect reviews the diffs
and evidence, integrates accepted commits and follows the project's Git delivery path.

The installer sets Astra 6.3 on Codex, worktrees and full implementation access as defaults for new T3 threads. Those
access settings do not authorize coding during a planning-only request. Use the
normal write-capable interaction mode for planning artifacts; Claude plan mode is
read-only.

Keep using existing architect threads after a profile update. When T3 reopens
Claude for an existing thread, it reads the current instructions and resumes
the saved conversation. A Claude process that is already running can keep the
earlier instructions across turns until T3 releases it. T3 normally releases
the process after 30 minutes idle. Pending work can delay release.

## How the profile is wired

T3's `claudeAgent` instance keeps the normal Claude Code login, settings and
global instructions in `~/.claude`; the installer never writes there. A second
Claude config directory is deliberately avoided: Claude Code locks and refreshes
its OAuth credentials per config directory, so two homes sharing one login would
race on token refresh.

The private profile `~/.t3/claude-architect` holds a link to the architect
skill under `.claude/skills` and an `instructions.md`
link to [the T3 instructions](t3-architect-instructions.md). The instance's
launch arguments add it to every session:

```text
--add-dir ~/.t3/claude-architect --append-system-prompt-file ~/.t3/claude-architect/instructions.md
```

Claude Code discovers skills under an added directory's `.claude/skills` with
their original names, and appends the instructions file after T3's own runtime
instructions. T3's `full-access` runtime mode maps to Claude's
`bypassPermissions`. Subagents run as T3 child tasks through the t3-code
`delegate_task` tool, which T3 shows as subagent pills in the parent chat;
the instructions forbid Claude's native Agent tool, whose subagents T3 cannot show.

The planner installer owns the default wherever it has been rolled out. T3's own
text generation (commit messages, pull request text, branch names and thread
titles) uses `gpt-6.3-astra` on Codex at low effort. The Claude instance’s
auto-compact window is 300,000 tokens, well below Opus's 1M-token context. The `codex`
instance stays enabled or disabled as the installer finds it.

Work leaves nothing behind. Each change runs on its thread's worktree branch and
lands through a pull request. T3's storage cleanup has `worktreeOnMerge`
enabled: once the pull request is merged, T3 removes the thread worktree unless
it has uncommitted changes. T3 does not delete the branch, so the architect
deletes the local branch after the merge, and removes each delegate's worktree
and branch once that delegate's commits are integrated or rejected.

Implementation delegates use `delegate_task` with `isolation: "worktree"`, which
starts each delegate's checkout from the parent's current local commit and runs
project setup; uncommitted edits are not copied. The architect commits what a
task builds on, names that commit as the task's base, and reviews the
delegate's diff from it. A delegate whose worktree does not start at the named
base resets to it before working.

## Install and verify

Install from the permanent main checkout. Its links serve live sessions.
Keep development in separate worktrees. Before updating a live checkout,
check for active consumers of any removed files and reconcile affected links.
The installer leaves unrelated skills and previous skill links alone.

```bash
cd ~/projects/qq-workflows
/home/qqp/.local/bin/qq-job -- python3 scripts/install-t3-openspec.py
python3 scripts/install-t3-openspec.py --check
/home/qqp/.local/bin/qq-job -- node scripts/verify-t3-openspec.mjs "$PWD"
```

The installer keeps the existing Claude display name, unrelated T3 settings,
provider instances and Claude launch arguments. On a machine set up by the earlier Codex installer it removes
only the Codex settings that installer owned (the dedicated home, setup mode and
binary path, and the provider display name); whether Codex is enabled does not
change. The old Codex
profile `~/.t3/codex` and its conversation history are left on disk. Conflicting
links, unowned profile files and conflicting `--add-dir` or
`--append-system-prompt-file` launch arguments are refused before writes. Changes
to owned files receive private backups under `~/.t3/backups/t3-openspec-architect-*`
with a restoration manifest. No credentials are read, printed or committed.

The skills and instructions are links, so edits to their sources apply to new
sessions without reinstalling. `--check` reports drift without writes. The verifier checks T3's settings, then
starts Claude Code with the instance's profile arguments in each workspace and
sends only the initialize control request. That reports the account,
the discovered architect skill and the effective
permission mode. It makes no model turn. Multiple workspace paths may be supplied.

T3 watches `~/.t3/userdata/settings.json`. If a particular version does not adopt
the new settings immediately, restart `t3code.service` when its threads are idle.
The existing listening address and project registry are unchanged.

## Roll back

Restore `~/.t3/userdata/settings.json` from the private backup recorded in the
installer's `manifest.json`; that re-enables the Codex profile when it was the
prior state. Start fresh threads. Without a backup, remove the installer's
`claudeAgent` launch arguments, display name and model selections; where an
earlier version of the installer disabled the `codex` instance, re-enable it in
T3's provider settings. The architect profile can remain unused. Do not delete `~/.claude` or the login.

Conversations started on Codex remain in T3's history and `~/.t3/codex`, but
cannot continue while the Codex provider is disabled. Delete `~/.t3/codex` only
when that history is no longer wanted.

## Validation

T3's service task limit includes threads in Claude Code, MCP servers, Git, and its
own Node processes. `spawn ... EAGAIN` together with an increasing cgroup
`pids.events` maximum counter indicates exhausted task capacity, independently
of provider authentication or storage paths. On qq-box, the 256-task limit was
exhausted by three provider processes and their MCP children. A bounded 512-task
limit supplies launch headroom. Apply a service property change without
restarting active conversations, and verify a new initialize probe using the
verifier above.

```bash
/home/qqp/.local/bin/qq-job -- python3 tests/t3-openspec-install-test.py
```

Installer tests exercise isolation from the Claude home, idempotence, provider
preservation, migration from the Codex profile, launch argument ownership,
private backups and ownership conflicts. Independent review checks the router
against the source handoffs and evaluates planning and delegated roles. Source
hashes verify the original grilling content; native discovery and installation
checks verify activation.

### Evidence for a decision

An exact lookup is useful once the lead knows which option to ask about.
If the failure was overlooking an option, replay the question from **before**
the owner named it. Compare alternatives against the same input. Lead with
the example that changes the decision, the assumption it breaks and the
limit on that inference. Keep the source, version and reproducer beside it.
Preserve a narrow question where a short answer already worked.

The private registry can opt in an individual project lead with
`decisionCards` keyed by registered thread ID. A value is a list of records
like this synthetic example.

```json
{
  "when": [["review", "wait time"], ["queue delay"]],
  "follow": [["which attempt"]],
  "path": "/absolute/private/location/comparison.txt",
  "sha256": "<digest of the exact UTF-8 file bytes>",
  "summary": "One request can have several attempts. Compare first checked delivery."
}
```

Each inner list requires every phrase. Any matching list selects the
record. Use words the owner actually uses for the situation. Include
paraphrases and test nearby unrelated questions. A short follow-up can
use the previous answer to identify its subject. The active parent gets
the matched evidence on prompt submission, independently of the standing
receipt. Workers keep the evidence supplied in their brief.

Budget 1,400 characters including paths within the 8,000-character hook.
Multiple matches use summaries. A changed or missing file withholds the
figures. A digest checks the snapshot only. Date claims by revision, retire
superseded evidence and rerun the source check when the underlying facts
change. Verify delivery and actual use separately. A standing receipt
alone cannot show which comparison informed a decision.

### Reports and standing project decisions

Send a workflow case through T3 to the destination returned by the installed
architect skill's `scripts/workflow_support.py route`. Start the message with
`[workflow case]`. Name the intended outcome, what the worker received,
the evidence and any local correction or outstanding risk. Leave proposed
workflow changes out of the report. On another host, use the linked destination
environment. Keep the message receipt. In the receiving seat, use
`workflow_support.py cases --open` for the oldest open topics first. Use `cases --case ID` for one report or `cases` for the full history. To close one, supply the
finding on stdin and run `workflow_support.py close --case MESSAGE_ID` with one of these outcomes.

- `--outcome adopted --trial ARTIFACT RESULT` identifies the original failing case or artifact and records what happened when the method was tried. Add `--hook THREAD SOURCE MARKER` for each affected local hook recipient. Give the exact T3 thread ID, the absolute registered passage path and distinctive literal text from that passage or its linked method entry. The helper checks the active native session’s receipt against the full current hook text before closing the case.
- For another host or a non-hook mechanism such as a worker brief, include `--operator MECHANISM ACTOR METHOD ARTIFACT RATIONALE RESULT` with the adopted outcome. Set `MECHANISM` to `other-host` or `non-hook`. Identify the actor and adopted method, cite a nonempty file by absolute path or give a verification artifact URL, explain why this delivery needs operator verification and record what the actor received. The journal labels this evidence as operator-verified. Repeat or combine the delivery flags to cover all affected recipients.
- `--outcome supplementary --related-case OTHER_ID` and `--outcome duplicate --related-case OTHER_ID` link the report to a different delivered case. Use `--outcome non-method` with the finding on stdin when the report closes without a method adoption.

The operator keeps the registration in `<T3 home>/workflow-support/registry.json`.
It contains the local `environmentId`, an `inbox` with the receiving environment
and thread IDs (`environmentId`, `threadId`), and `seats`, keyed by exact T3
thread ID. Each seat has a list of source passages with `scope`, absolute
`path`, and inclusive `start` and `end` text anchors. Give each start a unique
match. A passage can also list absolute paths under `methods`. The hook includes their content hashes, so editing a linked method refreshes its short route on the next prompt even if the route text stays the same. Register a replacement seat during transfer. For a report that predates
the message prefix, list its original message ID in `existingCases` on the
receiving host. Keep bindings and case evidence private.

Keep `scratchProject` under `architectProfile` to exclude the scratch project.
Old registrations can still carry `draftCheck`. A value of `true` leaves the
passage’s existing audience unchanged. Passages marked `"advisorOnly"` stay
private and are skipped. Existing reports and dispositions remain in the
private case journal.

A seat passage with `seatOnly: true` goes to that exact seat's lifecycle hook. Delegate packets omit it. To refresh the shared architect instructions for ongoing sessions, configure `architectProfile` with the installed instructions file as `path`, its registered `passages` and any `excludedProjects` IDs. Each lifecycle event checks the active parent provider against that file's actual launch flag. A switch to a different profile stops those reminders.

For art briefs, `briefSourceTerms` optionally maps a lead thread ID to lowercase subject words such as `["sleeve", "collar"]`. When the lead attributes a direction to the owner, the first design or implementation run can see matching sentences from the latest direct phone or web message before that attribution in the lead’s run. A correction can update the source. Excerpts over 640 characters in total, quotations already supplied, and reviewer assignments are skipped. Word overlap locates evidence and cannot verify intent. Remove the entry to disable this on that seat.

On Windows, create the registry directory under the session user's private T3
home with its inheritable user permissions. An elevated Python process creating
it with mode `0o700` can leave the ordinary T3 session unable to open it.
Preserve a working directory ACL on updates. After creating or syncing the
registry, run `scripts/install-workflow-hooks.py --check-access` in the
ordinary user's T3 shell. This checks the installed route and registered
passages and exercises the directory used for delivery receipts.

After installing the skill, run `scripts/install-workflow-hooks.py` with the
host's Python and `--codex-home` for each routed home. Review the two workflow
hooks in Codex for each home. Trust follows the path even when homes share a
file. After installation or a home switch, repeat with `--check`. It also checks
T3's selected Codex home and reads enabled and trusted status without changing
either. Confirm delivery on the next normal turn with the session receipt.
Claude settings also get `owner_notes.py hook` as its own `SessionStart` entry
(matcher `^compact$`): after a compaction it points the seat to the owner's
whole words and lists the thread's open owner notes.
A review's answer to a note is recorded as a cut of the review's own file
(`owner_notes.py answer --file`); one typed with `--text` is kept as the seat's
own words.
A note can record which version the owner said it of (`--about`, or the
`about` command for a note already listed); briefs built from the list show it.
Claude settings also get `worker_watch.py hook` on both events. It reads T3's
record of the seat's workers and tells the seat, once per change, when one
stopped on an error yet was handed back as finished, was queued and never started, has an open run with nothing
happening in it, or has gone hours without running or handing back.
`worker_watch.py list` prints every recent worker's last run.
A session start restores the relevant passages, including after compaction.
Prompt submission also resolves sessions whose T3 identity arrived after
startup. Unchanged passages add no text on subsequent prompt submissions. A delegated worker inherits its commissioning seat. Its lifecycle hook restores current versions of method files issued for that assignment. To correct a running worker within unchanged requirements, send the correction once with T3’s native steer. T3 stores the delivered message; `workflow_support.py steers --recipient CHILD --request ID` can recover its receipt after interruption. New assignments, changes to the method or scope, and result handoffs keep their full briefs or ledger entries. Test each rollout with
two seats in one checkout, a fresh worker and a correction to an existing
worker. A case is resolved when the relevant decision reaches the actor
and the old failure is caught.
