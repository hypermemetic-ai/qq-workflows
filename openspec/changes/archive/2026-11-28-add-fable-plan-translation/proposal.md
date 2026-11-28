# Proposal

## Why

Fable thinks a plan through more thoroughly than the other models, which makes
it the owner's choice of architect for planning. Its plans are sometimes written
so that the owner cannot follow them. Astra (`gpt-6.2-astra`) writes plainly, so
it restates each Fable plan before the owner reads it.

## What Changes

- When the architect is Fable, a reply that is mainly a plan, design or proposal
  for the owner to judge goes to Astra first, through one `delegate_task` call
  in wait mode. Astra gets Fable's text in the task and reads the conversation
  itself: the owner's messages and the architect's, without reasoning or tool
  calls. It returns the plan in plain language, adding and dropping nothing,
  and lists separately what the conversation asked for or agreed that the plan
  leaves out or contradicts.
- The owner's reply shows Astra's version, word for word, and below it a note
  from Fable, who has read Astra's version against what it meant: corrections,
  an answer to each thing Astra could not decode or found missing, or "no
  corrections". Fable's own
  text is not repeated in the reply; it stays readable in Astra's child thread,
  which the reply links.
- The owner can say "translate" to get the same treatment for Fable's previous
  message. Status reports, results and short answers are not translated.
- The installer stops disabling T3's Codex provider, which serves Astra. It
  still removes the settings the retired Codex profile installer owned. The
  verifier stops requiring Codex to be disabled.
- The default architect stays Opus. The step applies in threads where the owner
  picks Fable.

Out of scope: Astra observing or coordinating long tasks, and any change to how
delegates are chosen.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `t3-openspec-architecture`: adds the plan translation requirement for a Fable
  architect, and changes "T3-specific activation" so that installation leaves
  the Codex provider's enabled state as it finds it.

## Impact

- `docs/t3-architect-instructions.md`: a new section with the rule. Every new
  T3 Claude session reads it; threads already running keep the old text.
- `skills/t3-openspec-architect/references/plan-translation.md` (new): the
  fixed brief Fable sends Astra.
- `scripts/install-t3-openspec.py`, `tests/t3-openspec-install-test.py`,
  `scripts/verify-t3-openspec.mjs`: Codex is no longer disabled or required
  to be.
- `docs/t3-openspec.md`: describes the step and no longer says the profile
  disables Codex.
- The owner's machine rule (`~/.claude/CLAUDE.md`, outside this repo): one line
  making the Astra call a standing exception to "delegates run on Opus".
- Depends on T3's Codex provider being enabled and signed in. Each Fable plan
  costs one Astra call at medium reasoning effort.
