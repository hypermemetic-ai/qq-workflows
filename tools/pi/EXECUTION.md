# One checked outcome on Pi

A verified full-access Workflows primary starts one T3 app-owned Pi task at a
time. [The launcher](pi-architect) still starts with built-ins disabled.
[The bridge filter](t3-controls.ts) exposes only primary controls and permits
four internal T3 tools through nested calls from the execution controls.
It does not expose general messaging, dispatch, alternate MCP names or shell
access to the architect. Restricted sessions and ordinary delegated checks
keep the synchronous [approved-read route](execution.ts). The single-job
limit belongs to this profile, not T3: the branch, review, completion and
Git record each track one pending request. Do not lift just the dispatch
check; T3 can combine multiple task IDs in one delivery.

## Private process issues

`report_issue` takes one sentence about an observed workflow failure. It
uses the same background dispatch, one-job limit, history, steering, Stop
and review as `execute`. It is not a consultation or authorization to fix
or publish anything. This profile has no advisor tool. The child title,
opening message and corrections use fixed wording, never the complaint.

Only the reporting fork can index its inherited evidence and prepare a
short, paraphrased case. It gets neither shell nor general file or messaging
tools. A correction clears the draft. On a checked final answer it rechecks
the signed grant and the local registered Workflows inbox, then records
one case in the initialized private receiving journal. Only the summary
and source identifiers go to the inbox. The existing notice drain handles
other threads; a report from the inbox itself never queues a self-notice.

The returned case ID confirms storage, not resolution or a message read.
If interrupted around submission, check that ID with
`workflow_support.py cases --open` before reporting again. Stop cannot undo a committed case.
Replay of the same request never creates another case. A new request is
a new incident. The private trace stays on the source host.

## Dispatch and delivery

The same architect uses `execute` for investigation and implementation.
The assignment and existing permissions set the limits. An investigation
can run a test or write a fixture without authorizing a product change.
Old `execute_outcome` calls still count for pending work and Git records,
but are not an alternative way to start work.

For a background `execute`, supply `title` (up to 64 characters) and
`assignment` (one line, up to 200) for T3. For example, **Recover qq-relay** /
“Compare the earlier messaging system with T3 and identify what to reuse.”
Put the exact brief in `outcome`. The display fields are written separately,
not extracted from the brief. Keep private details out of them. This separates
child presentation from worker input; it does not hide the original tool
arguments, tool activity or streamed output from T3.

`execute` takes the projected active branch before the unresolved
call, including compaction, edits, images and the current prompt. It checks
T3 capabilities and requests the same Pi instance, model and thinking level.
Both sides use standard service, including at xhigh. Dispatch returns
the request ID and T3's next instruction, not the child's answer. End the turn
when waiting. T3 owns cancellation and completion, including failure while
the architect is busy. No Pi follow-up, timer or completion poll is used.

The [handoff](handoff.ts) lives under the private Pi directory in
`requests/<uuid>/`. The launcher routes by T3's app-owned task ID. Its
`clientRequestId` binds the request and a hash of the snapshot MAC. The
parent signs a grant after T3 identifies the child. The [child](worker.ts)
checks the original run's opening message and sender, thread, task, parent,
checkout, route, signed snapshot and single-use claim before activating the
task’s tools. Display text never grants authority. Old parents and pending
jobs retain the signed `QQ-EXEC` / `QQ-STEER` protocol until they drain.

Only ordinary work gets read, grep, find, ls, edit, write and guarded bash.
Each call rechecks authority. The bash spawn hook removes
T3 MCP variables and passes the literal command to `qq-job --shell-command`
once. Validation, permission hooks and command cards see the original call.
On infer1, both Bash and the primary's guarded controls use Linux `setpriv`
to signal the guard with TERM if Pi dies, checking the parent again after
arming the signal. This is not a rollback or a guarantee that a command
will obey TERM. These checks prevent accidental misuse, **not** a process
running as the same user. A full-access shell can still publish directly;
there is no OS sandbox.

Until the first successful worker compaction, every request starts with the
same inherited messages. Pi 1.10 chooses its cut from the child's local
entries. The worker adds the inherited messages to that first native summary
request, leaving the local cut and recent tool pairs intact. A failed or
cancelled attempt keeps the old prefix. Once Pi saves a summary, that
checkpoint starts the next prefix. The worker restores the exact assignment
and applied corrections that left the retained tail. The signed snapshot
and full trace stay available for audit.

This trades a fresh summary request and cache rebuild at the cut for a
stable, smaller prefix afterwards. Cache hits depend on the provider.
Pi still needs enough local work to choose a cut. This cannot rescue an
oversized initial request or guarantee that a summary fits.

Answer side questions normally. Use `control_outcome` with the returned ID:

* `steer`: send the exact `instruction` to the bound worker. Optionally
  give a safe one-line `summary` for T3, otherwise a generic notice appears.
  Saving the signed revision invalidates the old result before transmission.
  The worker matches T3's sender, run and unique message ID and needs a new
  check after consuming it. Failed steering revokes the grant even if the result
  reached the queue before the steer could be sent.
* `cancel`: revoke and ask T3 to cancel the task. Use this on conflicting
  scope, stop, or to close an interrupted/failed attempt after reconciliation.
  An idle T3 Stop is handled by T3 itself. Steering is cooperative. Neither
  steering nor cancellation undoes effects of commands already started.
* `accept`: review a verified notification against intervening owner input
  and give the review in `instruction`. An invalid, superseded or replayed
  receipt cannot substitute for the current checked delivery. A new owner
  turn after delivery requires fresh work before acceptance.

The primary verifies the server notification against T3's running projection
and checks the signed receipt and trace digest. The original child run must
have completed in the bound Pi session. T3 can mark the task completed
after a restart continuation even when the original run was cancelled.
A replacement process gets no authority to repeat it. A crash during review
can cause T3 to wake the parent twice; a repeated notification is not a new
checked delivery. This is not exactly-once execution or notification.

The primary replaces worker text in Pi's context with a bounded summary
and trace pointer. T3 itself can
retain the full streamed answer. Keep both Pi sessions, the private handoff
and the linked `execution/` trace next to the parent. The trace contains the
full answer even on overflow. A successful check after an edit or recoverable
error permits a return with prior failures flagged. Successful shell exit
alone does not establish that the check answered the right question.

Pi does not use goals or schedule reminders. Historical entries stay on
disk. A real background delivery can still wake the parent. Idle Stop may
send Pi no event. The next turn checks the task and revokes a stopped job.
Close that request with `cancel` after checking prior effects.
A reviewed report does not authorize publication. Acceptance,
commit and PR creation/merge check for newer input. These
checks are not atomic with an effect already starting.
The usual `qq_record` commit saves [project history](../../docs/execution.md#reopen-a-decision-from-git)
automatically. It links the original T3 discussion to the reviewed Pi branch,
worker assignment, corrections, delivery and Git change. No extra call or
turn selection is needed. Historical context cannot authorize publication.
Do not replay interrupted work on restart.
Check the task, files and trace first. If authority cannot be established,
stop and reconcile; a missing grant is not permission to start again.

## Offline verification on infer1

```sh
~/.local/bin/qq-job -- tools/pi/test-execution.sh
~/.local/bin/qq-job -- python3 -IB tools/pi/test-background/run.py
~/.local/bin/qq-job -- python3 -IB tools/pi/test-background/run.py --compact
```

The second test uses installed T3 0.1.16-qq.1 and Pi 1.10.0, the actual
launcher and generated bridge, an isolated loopback server, disposable home,
scripted model and a stand-in for the guard. It holds a child
while the parent answers another question. It exercises corrections, task
cancellation, idle Stop during model/tool work, queued Stop, success, failure,
busy delivery, overflow, history, replay and damaged/missing authority. The
SDK suite covers the restricted path, projected history and existing records.
It also kills disposable Pi and T3 processes during execution, after a
receipt and mid-review, then reopens the same database and sessions.
The reporting fixtures use a disposable inbox and exercise storage, replay,
failed submissions and cancellation. For a focused check without submission,
run `run.py steer issue-preview bad-copy wrong-opener wrong-send claimed snapshot`.
It reads T3's stored thread titles, task prompts, messages and mobile feed
items, verifies the worker received the private text, and stops the report
before preparation.

`--compact` reruns the history case with a long inherited conversation and
a synthetic token meter. The fixture cancels the first cut, then lets Pi
save two native summaries. It checks the provider prefix between cuts,
the exact assignment and correction, and the signed return and Git archive.
These tests cannot measure live cache hits or verify live inference,
sign-in, the production guard or recovery after host failure.
