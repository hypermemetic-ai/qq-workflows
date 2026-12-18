# Recovering Workflows commitments

Only the enrolled Workflows inbox receives this private view. On native
startup, compaction and each prompt, the hook recovers the reviewed work,
next check, holds and a few source quotes. The Pi primary gets the same
programme on its owner turn. Current owner input takes precedence. A quote,
including a report of success, has no authority to change a reviewed item.

From the active native primary, use the script in the Workflows checkout.

```sh
python3 -IB skills/t3-openspec-architect/scripts/work_programme.py show open
```

On Pi use `work_history({programme:"show",ref:"open"})`. Omit the ref to
include completed work. Follow an ID for its full rationale, then the
previous revision links to recover older evidence. Follow `event-RUN-POS`
for a quoted message with its exact T3 ID. For short responses that view
also points to the preceding published reply when the source is clear.
Use `events-1` for other unreviewed quotes. Follow printed page refs.
A read advances a bounded catch-up. Repeat the overview if still behind.

## Recording a decision

Record changed commitments only. Include the actual comparison, evidence,
reason or rejected approach in `detail`. Leave remaining checks, a blocker
or the condition for resuming in `next`. Check sources yourself. A valid
link establishes provenance, never that a particular test passed.

On native use `update` with a JSON object on stdin. On Pi pass that object as
`change` to `work_history({programme:"update",change})`. For example,

```json
{"revision":7,"items":[{"id":"restore","detail":"Cold reopen preserved plain text but lost captions.","next":"Compare captions after restart.","sources":["event-25-25000002"]}]}
```

Use the current revision. A newer owner message or concurrent edit can
invalidate it. Read again and reconcile. An existing ID accepts changed
fields and new sources. Earlier evidence remains in its history. A new ID
needs a title, status, detail, next and sources. Use `active`, `open`,
`waiting`, `paused`, `rejected` or `done`. Leaving a pause or reversing a
rejection needs a later, unreviewed direct owner event or message and an
explanation. One instruction can change several items in the same update.

Cite a message or event to mark that exact observation reviewed. Sources
can also refer to a run, PR, commit, HTTPS URL or absolute local path.
Closing a check requires an updated outcome, empty `next` and one of

- `check:<ordinal>` for a successful command in this T3 thread
- `receipt:<full-request-uuid>:<revision>` from a returned Pi attempt in this
  primary. Obtain the full ID and revision via `work_history({ref})`. The
  helper checks the signed current receipt only on a cited update.
- An existing evidence file on native. Pi never probes a caller's paths.

## Scope and recovery

Initial enrolment uses the native script with `init --through N` and an
array of reviewed items on stdin. N is the last reconciled completed run,
or zero to start at the beginning. Initialisation never replaces a file.
Keep private seed material outside the checkout. The owner-only database
in `$T3CODE_HOME/workflow-support/programme/` is bound to the registered
environment and primary. T3 is opened read-only. A missing registration,
worker session or stale provider cannot retrieve the programme.

The incremental index stores source IDs, hashes and labels. It does not
copy conversations. It samples up to 12,000 characters per visible source
and withholds likely secrets. It excludes synthetic input, schedules, peers,
delegated traffic and tools. A verified child completion can trigger a
published lead report. The wake itself is excluded. Only direct desktop,
web and mobile submissions count as owner evidence.

Automatic context is limited to 2,400 characters and manual pages to
12,000. A prompt advances up to 512 turn items or 384 messages, revisits
the live tail and incomplete projections, and flags a backlog. The
derived index retains up to 3,712 entries with separate allowances for
ordinary discussion, early and recent signals, incomplete and reviewed
items. If it trims observations, use the original T3 sources. Linked
history and reviewed versions remain intact. Pattern matching can miss
unusual wording or prioritize an irrelevant quote. It never closes work.
