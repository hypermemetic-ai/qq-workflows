# One checked outcome on Pi

The [launcher](pi-architect) starts with built-ins disabled. At session start
[execution.ts](execution.ts) selects tools. Pi's
[extension API](https://docs.pi.dev/latest/extensions) lets `prepareLoadout`
hide the worker inventory from the architect's provider request. A separate
`tool_call` guard rejects direct attempts. Workspace tools run through
`ctx.executeTool`, including Pi validation and permission hooks. A nested
shell command goes through `qq-job --shell-command` once. This is routing
inside an authorized process. Pi supplies no additional OS sandbox.

The architect asks `execute_outcome` for a result and its comparison.
The worker gets the active branch's projected messages before this call,
including the latest compaction and subsequent edits, the current system
prompt with execution guidance, the same registry, model and thinking
level. It runs synchronously in a separate Pi Agent and SessionManager.
It cannot call the architect controls or further agents. It can read the
launcher-approved paths. In a verified full-access Workflows launch it has
read, grep, find, ls, edit, write and guarded bash.

The parent gets a short conclusion and a trace pointer. The two JSONL
sessions link through `qq.execution` entries. The worker file lives under
`execution/` next to the parent session. Nested calls still emit Pi events
to the host. Their arguments and results stay out of the persisted parent
conversation. Corrections and cancellation invalidate an active return.
They do not undo side effects. On interruption reconcile the files and last
linked trace before retrying. There is no background worker to reclaim.

A successful check after an edit or recoverable error permits a return with
any prior failures flagged. A shell exit code alone cannot prove that the
command checked the right thing. The architect judges that. Permission
denial, a missing check or a nonterminal answer yields no accepted result.

[controls.ts](controls.ts) supplies the primary session's goal, advisor and
Git operations. An active goal gets one reminder before idle. Another
requires a different returned result and next test. Fresh input must be
reconciled, and blocked goals stay blocked. Restart restores the objective
at the next prompt. It never schedules a wake-up. Finishing needs evidence,
a delivered worker result and a current finish review. The Git command
records the selected transcript ranges and fingerprints privately, with
only the usual Workflow-Record trailer in Git. Keep both session files.

Run the offline tests from the checkout after installation.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- tools/pi/test-execution.sh
```

They use Pi's SDK, a scripted provider, a disposable Git repository and a
recorder in place of external control commands. No live sign-in, advisor,
permission prompt or provider response is tested.
