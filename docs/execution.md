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

## Brief a delegate

Give the outcome, access limits and relevant references. A delegate can use
[the shared skills](skills.md) from a separate checkout. Ask for the evidence
that would settle the question and leave room to report uncertainty.

- Compare design options against the same criteria. Give an example of the tradeoff, recommend one and preserve settled decisions.
- Check research against primary sources. Separate observation from inference and say what would change the conclusion.
- Reproduce the motivating case, keep the edit in scope and report changed paths and remaining limits.
- Test a case where the behavior belongs and one where it should be absent. Give the environment, steps, expected result and observation.
- Review independently against the brief. Identify impact, evidence, a way to reproduce each finding and any gaps in coverage.

For selected fixed evidence without tools, see [temporary inspection](inspection.md).

For further reading, see the [Codex subagent guide](https://learn.chatgpt.com/docs/agent-configuration/subagents),
[Claude Code forks](https://code.claude.com/docs/en/sub-agents#fork-the-current-conversation),
[Anthropic’s research system](https://www.anthropic.com/engineering/multi-agent-research-system)
and [Cognition on coupled decisions](https://cognition.com/blog/dont-build-multi-agents).
