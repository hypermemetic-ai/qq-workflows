# qq-workflows

Shared working methods and the tools that support them.

| Work | Where to start |
| --- | --- |
| Finish a merged Workflows topic from the shared main checkout | [Finish command](scripts/finish-topics.py) |
| Test a workflow change or inspect an older recorded commit | [Design and execution](docs/execution.md) |
| Draw, compare or revise a movement in the game | [Animation](docs/animation/README.md) |
| Check a visual effect in play | [Effects](skills/3sen-effects/SKILL.md) |
| Extract a foreground, vectorize an image, stitch photos or audition generated sound | [Media toolkit](tools/local-ai/README.md) |
| Plan or direct a 3SEN Models assignment | [Character modeling architect skill](skills/character-modeling-architect/SKILL.md) |
| Build or review a 3SEN character in Humanoit | [Character brief](docs/modeling/README.md) |
| Maintain an older character source | [Tools and fitting lessons](docs/modeling/review.md#older-character-sources) |
| Install shared skills for Codex and Claude Code or migrate a profile | [Skills and rollout](docs/skills.md) |
| Inspect a large batch of evidence inside Codex | [Temporary inspection](docs/inspection.md) |
| Evaluate an instruction change or a model transition | [Paired replies](tools/instruction-eval/README.md) · [Instruction inventory](tools/instruction-load/README.md) |
| Find the active owner instructions for Codex | The user's private `~/.codex/AGENTS.md` |
| Check a checkout's branch, upstream and pending changes | [Git status helper](scripts/git-status.mjs) — run it with Node from the checkout you want to inspect |
| Run a resource-intensive job | [Job limits and placement](docs/agent-resource-protection.md) |
| Keep live study inputs at their original paths | [Study holds](storage/study-hold.md) |
| Operate a workstation service | [Host monitoring](monitoring/README.md) · [Storage tiers](storage/README.md) · [Scheduled search indexing](docs/zg-index-scheduler.md) |

To finish a topic manually after a checked merge, run `python3 scripts/finish-topics.py --apply t3/BRANCH=FULL_SHA` from shared main to fast-forward it and retire the released local branch. Preview by omitting `--apply`. The command needs exclusive use of shared main and the topic being retired. Pass `--release-checkout PATH` only after all writers and readers have released a disposable checkout you own. If a reset or rebase left an earlier commit recoverable only from local history, cleanup shows its SHA and keeps the checkout or branch so you can retain the commit. The command reports partial progress and why it kept any branch configuration or cached references. T3-managed worktrees and studies use their owning service.
