# Design and execution

## Native Codex assignments

Answer from the evidence already available when it settles the question. For a substantial [workflow case](../skills/t3-openspec-architect/references/workflow-cases.md), ask the advisor to challenge the priority before choosing a fix.

When [the project brief](../AGENTS.md) calls for a worker, use `spawn_agent(fork_turns="all")`. Give the worker one outcome you can check. Keep the investigation, edits, tests and corrections together. The worker executes directly. The lead runs status, advice and landing commands separately from the investigation.

## Frame a check

Suppose a lead started building before the owner had chosen a design. Replay the request at that decision with the old and revised instructions. Does the lead surface the unresolved choice? Repeat with the choice already settled. Does the lead now proceed? Inspecting the prompt establishes what reached the lead. The two decisions show whether the change helped.

A fork inherits a snapshot, including any prior compaction. Forward later corrections and recheck the affected result. If an assumption fails, bring the evidence back before building on it. Give concurrent writers disjoint files. For a blind review, supply the intent, constraints, work and reference without the maker's preferred answer.

Earlier versions use `fork_context=true` and can omit current tool output. If full history is unavailable, report the limitation and preserve existing controls.

## Reopen a decision from Git

The Codex commit command below and Pi's `git` commit save the design and checked work privately. Git receives the subject, change and [trailer](https://git-scm.com/docs/git-interpret-trailers).

Inspect the staged diff against the latest owner direction. On native Codex, use the [scoped commands](#scoped-workflows-controls) to commit it and run `check HEAD` before landing. Stop publication if the check fails. Under the job guard, `--from` can extend the native work range and repeated `--work CHILD_UUID` can disambiguate workers. Neither is needed to follow a T3 handoff. To inspect either part of a saved record, run the corresponding command.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -IB tools/change_record.py show HEAD --section design
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -IB tools/change_record.py show HEAD --section work
```

Commit keeps normal Git hooks. It requires a finished fork with inherited owner input. It checks saved owner messages before and after making the local commit. On changed direction, steer, recheck and reconcile before using the latest item ID the tool requests. A failed check leaves any local commit for inspection. Checks see persisted messages only. Reconciliation records the lead's judgment. It cannot prove a correction worked.

`show` opens a recorded commit or a merge with one recorded change. It verifies the private archive against the trailer's SHA-256 digest and, for new commits, matches the subject and Git tree. `design.context` follows a unique native thread and turn to the original T3 messages. Its window starts at the latest inbound handoff's covered interval (otherwise the start of the same thread) and ends at the assignment. `design.events` and `work` follow the native assignment, side questions, corrections and worker results. Earlier discussion is never commit authority.

`pinned: true` means the context survives offline in the private archive. Legacy records can recover **unpinned** context from local T3 without rewriting history. `unavailable` identifies missing or ambiguous sources or a window over 1,000 messages or two million characters. A passing `check` verifies the native receipt. Design decisions may still be missing.

Back up `$XDG_DATA_HOME/qq-workflows/records` (default `~/.local/share/qq-workflows/records`) privately. A clone alone lacks the conversation. Keep sensitive content out of visible dialogue. Restricted text may be omitted. Tool bodies, reasoning and attachments remain in their original storage.

## Enforcement and portability

Keep the native fork visible to the architect. In a dedicated Codex profile where housekeeping runs separately, [the routing guard](../tools/execution_guard.py) handles both PreToolUse and SubagentStart as a command hook. Use the same absolute command for both, `python3 -IB /absolute/path/to/tools/execution_guard.py`. For a single conversation append `--session NATIVE_SESSION_UUID` to both commands. This also permits the specific lead controls listed below. [Codex requires review](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) of both hook definitions before activation. The isolated [native test](../tests/inherited-execution-test.py) exercises ordinary and code-mode dispatch without changing any profile.

The guard redirects parent shell, edit and local image calls and rejects blank maker launches. A deliberate fresh verdict uses the task name `blind_review`. This is a routing aid. It cannot police hosted tools, every integration or input to a running process. Parent and child can share the same hook session ID. The child's agent ID distinguishes them. Keep the strict guard off a shared profile where it would disable required parent shell duties. For selected fixed evidence without tools, [temporary inspection](inspection.md) remains available.

[Codex](https://learn.chatgpt.com/docs/agent-configuration/subagents) recommends moving noisy work off the main thread. [Claude Code](https://code.claude.com/docs/en/sub-agents#fork-the-current-conversation) also supports an inherited fork. Check the installed host before relying on it. [Anthropic's production research system](https://www.anthropic.com/engineering/multi-agent-research-system) supports giving separable work clear objectives, boundaries and outputs. [Cognition's account](https://cognition.com/blog/dont-build-multi-agents) describes the risk of splitting coupled decisions. One checkable outcome is our interpretation. Neither source establishes a universal task size or a quality gain here.

## Scoped Workflows controls

The scoped guard also admits `git status --short --branch`, `git diff --cached --stat` and `git diff --cached --check`. The maker checks the detailed diff and stages just its paths.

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
