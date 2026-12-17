# Design and execution

Decide what would change your answer here. Need evidence or action? Use native spawn_agent with fork_turns="all" for one outcome you can check. Keep its investigation, edits, tests and corrections together. Keep status and advisor calls separate from searches. The fork executes directly and returns the result, contrary evidence and pointers. Steer on changes. Check the latest owner direction before accepting. Use fresh context only for a justified blind read. Lead, use tools/change_record.py to record the change at commit.

## Choose the task

Keep the purpose, alternatives, method, authority and final judgment in the conversation. Answer from known facts directly. A fork starts where an answer needs an observation, a calculation or a change. It ends when the result can inform the next decision. Give it the outcome, comparison and limits. If an assumption breaks, return what broke before building on it.

For example, deciding whether two retreats should differ in recovery belongs here. Checking whether the longer one escapes the original pursuing mid and still allows the first reply belongs in one fork. Keep both fighters, the control and corrections together. A second fork can check independently whether the reference shows support during that same interval. Neither check authorizes drawing or a new design.

## Keep the work together

Use the same model and effort. In Codex use full history explicitly. Earlier native versions use `fork_context=true` and can omit current tool output. Check what the harness provides. A task-only handoff cannot stand in for history. Keep required role, job, approval, status, steering and landing controls available. If the harness cannot fork, state the limitation and preserve existing controls.

A fork inherits a snapshot, including any prior compaction. Forward corrections to the running fork and require a changed result or stop. Reopen the decisive evidence and compare it with the latest direction before adopting. Keep shared files and external effects in mind. Use disjoint edit scopes. Keep irreversible actions with the authorized lead. A failed check goes back to its maker while the premise holds.

The maker opens the relevant procedure at the point of use. For a blind finished review supply the chosen design, constraints, actual work and reference without the maker’s preferred answer. Keep the lead responsible for integrating the result.

## Reopen a decision from Git

In Workflows, the ordinary Codex commit below or Pi's `qq_record` commit automatically saves the description (the Git subject), design and checked work. There is no separate ticket, capture call or manual transcript selection. Only the subject, change and [Git trailer](https://git-scm.com/docs/git-interpret-trailers) belong in Git. Keep existing or explicitly requested OpenSpec work intact.

Stage only the intended files and inspect the staged diff. Run the following in the parent under the normal job guard. `--from` can still extend the native work range, and repeated `--work CHILD_UUID` can disambiguate native Codex workers. Neither is needed to follow a T3 handoff.

```sh
python3 -IB tools/change_record.py commit -m 'Describe the result'
python3 -IB tools/change_record.py check HEAD
python3 -IB tools/change_record.py show HEAD --section design
python3 -IB tools/change_record.py show HEAD --section work
```

Commit keeps normal Git hooks. It requires a finished fork with inherited owner input. It checks the saved owner messages before and after making the local commit. On changed direction, steer, recheck and reconcile before using the specific latest item ID the tool requests. Check the recorded commit again immediately before adoption. A failed check leaves any local commit for inspection. Never publish that result unchecked. Checks see persisted messages only. An explicit reconciliation records the lead's judgment, it cannot prove a correction worked.

`show` opens a recorded commit or a merge with one recorded change. It verifies the private archive against the trailer's SHA-256 digest and, for new commits, matches the subject and Git tree. `design.context` follows a unique native thread and turn to the original T3 messages, not a handoff summary. Its window starts at the latest inbound handoff's covered interval (otherwise the start of the same thread) and ends at the assignment. This is conversation context, not a guessed topic boundary. `design.events` and `work` follow the native assignment, side questions, corrections and worker results. Earlier discussion is never commit authority.

`pinned: true` means the context survives offline in the private archive. Legacy records can recover **unpinned** context from local T3 without rewriting history. `unavailable` identifies missing or ambiguous sources or a window over 1,000 messages or two million characters. A passing `check` verifies the native receipt, not that every design decision was captured.

Back up `$XDG_DATA_HOME/qq-workflows/records` (default `~/.local/share/qq-workflows/records`) privately. A clone alone lacks the conversation. Keep sensitive content out of visible dialogue. Restricted text may be omitted. Tool bodies, reasoning and attachments are not copied; full traces still need their original storage.

## Enforcement and portability

Keep the native fork visible to the architect. In a dedicated Codex profile where housekeeping runs separately, [the routing guard](../tools/execution_guard.py) handles both PreToolUse and SubagentStart as a command hook. Use the same absolute command for both, `python3 -IB /absolute/path/to/tools/execution_guard.py`. For a single conversation append `--session NATIVE_SESSION_UUID` to both commands. This also permits the specific lead controls listed below. [Codex requires review](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) of both hook definitions before activation. The isolated [native test](../tests/inherited-execution-test.py) exercises ordinary and code-mode dispatch without changing any profile.

The guard redirects parent shell, edit and local image calls and rejects blank maker launches. A deliberate fresh verdict uses the task name `blind_review`. This is a routing aid. It cannot police hosted tools, every integration or input to a running process. Parent and child can share the same hook session ID. The child's agent ID distinguishes them. Keep the strict guard off a shared profile where it would disable required parent shell duties. For selected fixed evidence without tools, [temporary inspection](inspection.md) remains available.

[Codex](https://learn.chatgpt.com/docs/agent-configuration/subagents) recommends moving noisy work off the main thread. [Claude Code](https://code.claude.com/docs/en/sub-agents#fork-the-current-conversation) also supports an inherited fork. Check the installed host before relying on it. [Anthropic's production research system](https://www.anthropic.com/engineering/multi-agent-research-system) supports giving separable work clear objectives, boundaries and outputs. [Cognition's account](https://cognition.com/blog/dont-build-multi-agents) describes the risk of splitting coupled decisions. One checkable outcome is our interpretation. Neither source establishes a universal task size or a quality gain here.

## Scoped Workflows controls

Use the mandatory role check and standalone Git status helper unchanged. The scoped guard also admits `git status --short --branch`, `git diff --cached --stat` and `git diff --cached --check`. The maker checks the detailed diff and stages just its paths. Keep policy, approval and job limits in force. Retain an unresolved choice in the conversation.

On infer1 the following forms keep control calls separate. The advisor also accepts `--consult` and `--advise --finish`. Use the same quoted delimiter. The change command accepts an optional `--from` and then an optional `--reconciled` before the single-quoted subject. Run checks from the checkout.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I ~/.t3/claude-architect/.claude/skills/t3-openspec-architect/scripts/astra_reply.py --advise <<'DRAFT'
Draft, evidence and what continues
DRAFT
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I ~/.t3/claude-architect/.claude/skills/t3-openspec-architect/scripts/workflow_support.py cases --open
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I -B tools/change_record.py commit -m 'Describe the result'
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I -B tools/change_record.py check HEAD
```

When trust or the matching native session is absent, these instructions and the record checks remain available. Direct tool access may still be possible. A scoped hook has no authority over a successor session.
