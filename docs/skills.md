# Shared skills

Codex and Claude Code discover the same skill directories through their
user profiles. This works for an architect, a delegate in a new worktree
and a project outside Workflows. The description tells the model when the
method applies. Open the guides relative to the skill file. For links within
a guide, resolve the guide's real path first.

| Task | Entry point |
| --- | --- |
| Plan, edit or review a character | [Character modeling](../skills/character-modeling-architect/SKILL.md) |
| Draw or review fighter motion | [Animation](../skills/3sen-animation/SKILL.md) |
| Check a visual effect | [Effects](../skills/3sen-effects/SKILL.md) |
| Evaluate a workflow or use the grilling interview | [Optional architect reference](../skills/t3-openspec-architect/SKILL.md) |

Ordinary research, design, delivery and review need no category. See
[design and execution](execution.md) for examples. Share the task and the
evidence that matters. Name a skill or a particular guide when it helps.
Project permissions and the owner's standing instructions still apply.

## Install

Use a permanent, reviewed checkout with Git symlinks enabled. Delegates
need read access to the checkout including its docs and tools. Linked
readers see changes immediately. Never point them at a disposable worktree.
Run as the harness user on each machine.

```sh
python3 -IB scripts/install-skills.py
python3 -IB scripts/install-skills.py --check
```

The defaults are `$CODEX_HOME/skills` and `$CLAUDE_CONFIG_DIR/skills`,
falling back to `~/.codex/skills` and `~/.claude/skills`. For independent
provider homes, including a configured shadow home, pass the actual skill
directories as positional arguments. Homes that share a skills directory
need one installation. On Windows use `python` and a checkout and user
account that support symbolic links. The command leaves unrelated entries
alone and stops on a name conflict. It never edits settings or hook files.

## Switch an existing installation

- Inspect the old private mapping locally. Keep standing owner instructions,
  machine and service safeguards in the usual harness instructions. Preserve
  project decisions in their authorized project location. Keep private
  methods scoped to their intended readers. Never copy a private bundle,
  conversation or evidence into the shared skills.
- Check each logical profile and project override. Retire the old Claude
  profile's `--add-dir` and `--append-system-prompt-file` arguments and the
  old commands for `workflow_support.py hook`, `owner_notes.py hook`,
  `worker_watch.py hook` and `execution_guard.py` where configured. Back up
  settings privately and leave other commands, approvals and links alone.
  Drain older readers before changing linked sources. Removing the old
  bundle first can reactivate old hooks.
- Switch T3 and the skills together. T3 no longer needs compiled documents,
  a role mapping or a publisher. Retire the server's
  `T3CODE_WORKFLOWS_HELPER` setting with the corresponding release. Leave
  previous versions intact for rollback. Use the
  [standalone finish command](../README.md) only for explicitly released
  topics. T3 manages its own worktrees.
- Leave historical data in place, including the private registry and
  journals. [Pi](../tools/pi/RUNTIME.md#shared-methods) still uses registered
  sources and policy pins. Check existing registrations before rollout.
  The scripts under `skills/t3-openspec-architect/scripts` still support
  `owner_notes.py list`, `workflow_support.py cases` and
  [programme history](work-programme.md) on the authorized account.
- To roll back, remove only the skill links created by this installation.
  Restore the previous checkout, service and saved settings together.

## Verify discovery

Run `npm test` under the host job guard. In fresh Codex and Claude Code
sessions, check the skill list in the project and a delegate worktree.
Open `character-modeling-architect`, follow the character brief, the
finished figure and the independent review guide. Check an unrelated
request after compaction for duplicate guidance. With restricted permissions
check what the harness actually allows and report any inaccessible guide.
The installer's link check alone cannot verify tool access.
