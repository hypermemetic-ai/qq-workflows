# Recovering Workflows commitments

Ordinary prompts get no reminder. After an interruption, compaction, reopen
or provider change the enrolled Workflows lead gets active work and owner
input that still needs checking. Earlier reports are available by reference.
Current owner input takes precedence. Recovery never restarts work after Stop.

From the active native primary, use the script in the Workflows checkout.

```sh
python3 -IB skills/t3-openspec-architect/scripts/work_programme.py show open
```

On Pi call `work_history({view:"open"})` by itself. Use `view:"all"` to
include completed work. Use `work_history({view:"detail",ref})` with a listed
ID for its full rationale, then follow the
previous revision links to recover older evidence. Follow `event-RUN-POS`
for a quoted message with its exact T3 ID. For short responses that view
also points to the preceding published reply when the source is clear.
Use `events-1` for other unreviewed quotes. Follow printed page refs.
A read advances a bounded index. Repeat the overview if still behind.

## Checking completion

Keep the current outcome in an `active` item with evidence and the next
check. Close it only on evidence, or explain why it must wait. Other open,
waiting and paused work stays available without blocking this check.

Native `astra_reply.py --advise --finish` includes this review in the
existing consultation. Only an explicit ready decision for the same
running turn can advance the checkpoint. On Pi, read
`work_history({view:"review"})`, check the result against
the original request, then use
`work_history({action:"finish",change:{revision}})`.
An active item, an incomplete review, a stop or newer input leaves the
checkpoint in place. A successful check never closes a work item by itself.

Use `show review` to inspect the same input on native. For a long catch-up,
read the named events and follow the original T3 message ID for long text.
Record outstanding commitments first. To acknowledge an answered question
without creating a work item, pass the following to `update` with the current
revision and the specific owner events examined. Then read the next review.

```json
{"revision":7,"items":[],"reviewed":["event-10-42"]}
```

## Recording a decision

Record changed commitments only. Include the actual comparison, evidence,
reason or rejected approach in `detail`. Leave remaining checks, a blocker
or the condition for resuming in `next`. Check sources yourself. A valid
link establishes provenance, never that a particular test passed.

On native use `update` with a JSON object on stdin. On Pi pass that object as
`change` to `work_history({action:"update",change})`. For example,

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

The incremental index stores source IDs, hashes and provenance. It does not
copy conversations. It samples up to 12,000 characters per visible source
and withholds likely secrets. It excludes synthetic input, schedules, peers,
delegated traffic and tools. A verified child completion can trigger a
published lead report. The wake itself is excluded. Only direct desktop,
web and mobile submissions count as owner evidence.

Recovery is limited to 2,400 characters, completion review to 7,200 and
manual pages to 12,000. Each index pass advances up to 512 turn items or
384 messages, revisits the latest and incomplete entries, and flags a
backlog. The index trims linked entries and reports. Unchecked owner
references remain until reviewed. The initial upgrade takes its checked
boundary from the original enrolment, replaying previously trimmed sources
as needed. Earlier versions and links remain intact.
