---
name: t3-openspec-architect
description: Guide T3 design work, delegated research and implementation. Use Matt Pocock’s original grilling method when the owner asks for it.
---

# T3 architect

Keep task counts and worker briefs internal. Use the owner's normal conversation as the handoff when it supplies the needed decision.

## Parent architect

Work with the owner as the architect's instructions say. When the owner asks
to be grilled, follow the [original grilling skill](references/grilling.md).

Carry settled decisions forward. Resolve routine details yourself, using a cheap trial when it helps. Ask the owner when a consequential preference remains open or the work requires a material change to the scope, direction or cost they authorized.

When implementation is requested, delegate under the contracts below.
Review each delegate's output, diff and checks before integrating accepted
commits. Track progress and finish the project's own Git delivery path.

## Delegated agents

A brief gives the goal, the source to work from (the reference itself, not a
summary of it), the hard limits and where to stop, short enough to read on a
phone. Give the worker enough detail to act independently. Write the worker brief from the agreed outcome. Share the internal plan when requested.

Delegates follow their assignment. The parent conducts the interview.

A delegate messages its parent for a decision it needs, a blocker, work ready
to look at or its finished result. It sends no acknowledgments and no progress
notes; its own thread shows its progress.

- **Research:** investigate the assigned question without changing project
  files; return evidence with source locations and what remains uncertain.
- **Implementation:** receive task IDs, base commit, artifact context,
  file ownership and acceptance criteria. First confirm the worktree's HEAD
  is the base commit. Edit, test, fix and commit within the assignment;
  return commits, checks and unresolved issues for review. The parent owns
  task progress and delivery.

Delegates are T3 child tasks started with `delegate_task`, never Claude's
native Agent tool. Implementation delegates use `isolation: "worktree"`,
each started from the parent's current local commit: commit what the task
builds on first and name that commit as its base. Review each delegate's
changes as the diff from its base; overlapping work runs, and is integrated,
one at a time. After integrating or rejecting a delegate's work, remove its
worktree and branch; before delivery, `git worktree list` shows no leftovers.
