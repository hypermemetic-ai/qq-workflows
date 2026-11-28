# Proposal

## Why

The first brief told Astra to restate a Fable plan in the same order, adding
and dropping nothing. On the first plan it handled, the result was a
paraphrase in Fable's shape. The owner, 2026-11-28: "micromanaging the
response shape is making it worse. this is only useful if it's more
intelligently composed and pleasant to read than fable's original", and then
"Have Astra do the writing here, it's better at this stuff. It understands
being concise and to the point."

## What Changes

- Astra composes the message the owner reads: what leads, the order, the
  length and what is left out are its own. It keeps the meaning exact and
  leaves the design to the architect.
- Astra wrote its own brief, and writes any later one. The brief gives no
  rules about order, length or layout.
- The two fixed lists ("Could not decode", "Missing from the plan") are gone.
  Astra says in its message what is unclear or missing, when that would change
  the owner's decision.
- Fable's note under Astra's version now also restores anything Astra cut
  that the owner needs to judge the plan.

Unchanged: when the step runs, the model and effort, the word-for-word reply
with a link to the child thread, "translate", and what happens when Astra is
unavailable.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `t3-openspec-architecture`: the requirement "Plan translation for a Fable
  architect" lets Astra compose the message and drops the fixed lists.

## Impact

- `skills/t3-openspec-architect/references/plan-translation.md`: Astra's own
  brief replaces the first one.
- `docs/t3-architect-instructions.md`: what Fable's note covers.
- `docs/t3-openspec.md`: the description of the step.
- The laptop's profile holds copies, so the two files are copied there after
  the merge.
