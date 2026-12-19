# Design and execution

## Frame a check

Suppose a lead started building before the owner had chosen a design. Replay the request at that decision with the old and revised instructions. Does the lead surface the unresolved choice? Repeat with the choice already settled. Does the lead now proceed? Inspecting the prompt establishes what reached the lead. The two decisions show whether the change helped.

A fork inherits a snapshot, including any prior compaction. Forward later corrections and recheck the affected result. If an assumption fails, bring the evidence back before building on it. Give concurrent writers disjoint files. For a blind review, supply the intent, constraints, work and reference without the maker's preferred answer.

## Reopen a decision from Git

Some earlier commits have a trailer that points to a private Workflows record. To read an existing record on its original host:

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -IB tools/change_record.py show HEAD --section design
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -IB tools/change_record.py show HEAD --section work
```

The archive lives under `$XDG_DATA_HOME/qq-workflows/records` (default `~/.local/share/qq-workflows/records`). Pi’s recorded-commit control also uses this format.

## Enforcement and portability

In a dedicated Codex profile configured for mandatory forks, [the routing guard](../tools/execution_guard.py) handles both PreToolUse and SubagentStart as a command hook. Use the same absolute command for both, `python3 -IB /absolute/path/to/tools/execution_guard.py`. For a single conversation append `--session NATIVE_SESSION_UUID` to both commands. This also permits the specific lead controls listed below. [Codex requires review](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) of both hook definitions before activation. The isolated [native test](../tests/inherited-execution-test.py) exercises ordinary and code-mode dispatch without changing any profile.

The guard redirects parent shell, edit and local image calls and rejects blank maker launches. A deliberate fresh verdict uses the task name `blind_review`. This is a routing aid. It cannot police hosted tools, every integration or input to a running process. Parent and child can share the same hook session ID. The child's agent ID distinguishes them. Keep the strict guard off a shared profile where it would disable required parent shell duties. For selected fixed evidence without tools, [temporary inspection](inspection.md) remains available.

[Codex](https://learn.chatgpt.com/docs/agent-configuration/subagents) recommends moving noisy work off the main thread. [Claude Code](https://code.claude.com/docs/en/sub-agents#fork-the-current-conversation) also supports an inherited fork. Check the installed host before relying on it. [Anthropic's production research system](https://www.anthropic.com/engineering/multi-agent-research-system) supports giving separable work clear objectives, boundaries and outputs. [Cognition's account](https://cognition.com/blog/dont-build-multi-agents) describes the risk of splitting coupled decisions. One checkable outcome is our interpretation. Neither source establishes a universal task size or a quality gain here.

## Scoped Workflows controls

The scoped guard also admits `git status --short --branch`, `git diff --cached --stat` and `git diff --cached --check`. The maker checks the detailed diff and stages just its paths.

For a profile with that guard enabled, use its scoped controls on infer1. The change command accepts an optional `--from` and then an optional `--reconciled` before the single-quoted subject. Run checks from the checkout.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I -B tools/change_record.py commit -m 'Describe the result'
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I -B tools/change_record.py check HEAD
```

These commands apply to profiles with the scoped guard enabled.
