# Migrating the T3 Claude profile and workflow hooks

T3 supplies the compiled instructions for each project listed in the private
`workflow-support/instructions.json` under the T3 home. Membership in the
version 1 `projects` map covers the whole project, including workers and
threads with no work type. The host selects the documents. The hooks never
read the documents or try to match the rules.

The old reader uses the T3 thread projection and strong provider session ID.
For an enrolled project it skips the registry, delivery receipts, evidence,
worker methods, notes, notices, programme recovery and clock. An old receipt
cannot trigger a withdrawal message or prove current delivery. Where both
systems are installed, an unresolved project or unreadable routing file
suppresses legacy disclosure. A missing routing file retains standalone
behavior. Keep the file in place during updates and replace it atomically.

## Rollout

Use the ordinary T3 account on each host. The T3 home defaults to `~/.t3`
and honors `T3CODE_HOME`. Back up the private settings, hooks, registry and
copied profile before updating them. Keep their permissions and any existing
links. Windows files need to remain readable by the session user.

1. Stage the matching T3 host and helper versions first. Keep the existing
   provider homes, private operational instructions and command paths.
   The [architect skill](../skills/t3-openspec-architect/SKILL.md) is an
   optional reference. The old `instructions.md` target is intentionally empty.
2. Use the appropriate host procedure below. The settings migration strips
   the profile's own `--add-dir` and `--append-system-prompt-file` arguments,
   including project overrides. Other arguments, provider choices, runtime,
   model selection and credentials stay as found. `--check` reports pending
   changes with exit code 1. A conflict or invalid input returns 2.
3. Enable projects in the private manifest once the host can supply their
   content. Preserve the old registry for remaining consumers, case history
   and project bindings. Old profile passages, delegation and model grants
   have no effect. Keep required local operating constraints in the active
   private sources before retiring any registry passages.
4. Check a fresh provider session, a resumed or compacted session and a
   worker. Confirm a selected document occurs once in the host input. Run
   `workflow_support.py context --lifecycle --thread THREAD` from the installed
   scripts directory for a migrated project and check for empty output.
   Repeat on a standalone seat with a known passage and confirm it is still
   present. An already running process may retain its previous prompt until
   it exits. Let active conversations finish.
5. After the last standalone consumer is retired, remove only the old
   command entries from Claude settings and each logical Codex hooks file.
   Look for `workflow_support.py hook`, `owner_notes.py hook` and
   `worker_watch.py hook` on session start, prompt submission and pre-tool
   events. Leave other commands in the same groups intact. Some homes share
   a file through a link.

### Linked Linux profile

Run from the permanent checkout when ready to activate its links. Updating
that checkout immediately changes what linked readers see.

```sh
python3 -IB scripts/install-t3-openspec.py --check
python3 -IB scripts/install-t3-openspec.py
python3 -IB scripts/install-t3-openspec.py --check
node scripts/verify-t3-openspec.mjs
```

The installer checks ownership and restores the compatibility links under
`claude-architect`. It refuses unrelated files at those paths. Replaced
settings or owned instruction copies have a restoration manifest under
`backups/t3-openspec-architect-*` in the T3 home. The Node verifier checks
the settings without starting Claude. Supplying workspace paths also probes
Claude initialization without a model turn.

### Copied Windows profile

From the same revision, copy the entire `skills/t3-openspec-architect/`
tree to `claude-architect/.claude/skills/t3-openspec-architect/` in the T3
home, materializing linked references. Copy the empty
`docs/t3-architect-instructions.md` over the old owned
`claude-architect/instructions.md`. Use the settings-only mode so the
installer leaves the copied files in place. Run from the matching checkout
or transfer the installer separately and adjust its path.

```powershell
python -IB scripts/install-t3-openspec.py --settings-only --check
python -IB scripts/install-t3-openspec.py --settings-only
python -IB scripts/install-t3-openspec.py --settings-only --check
```

For rollback, coordinate removal of the project's enrollment with the
host switch. Restore the prior private files and helper revision together.
Restoring old readers while the host supplies instructions can duplicate text.

## Standalone compatibility

Running `scripts/install-workflow-hooks.py` without options makes no changes.
Only an existing standalone setup that needs its registry reader installed
uses `--legacy`. This installs the passage command for session start and
prompt submission only. It refuses duplicate or conflicting definitions.
Use `--codex-home PATH` for each routed home. Review hook trust in each
logical home. `--check` checks definitions and Codex trust including the
selected T3 home. `--check-access` tests the registered route, standalone
sources and cache directory as the session user.

The installed scripts keep their original paths. `owner_notes.py words`
reads direct history, `owner_notes.py list` shows saved notes and
`worker_watch.py list` reads worker state. See the [programme commands](work-programme.md)
for an existing private history. `workflow_support.py steers --recipient CHILD
--request ID` looks up a delivered correction.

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

The receiving host keeps past reports in its private journal. Use `workflow_support.py cases --case ID` for one report or `cases` for the history. To record a finding, supply the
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

A seat passage with `seatOnly: true` goes to that exact seat's lifecycle hook. Delegate packets omit it.
