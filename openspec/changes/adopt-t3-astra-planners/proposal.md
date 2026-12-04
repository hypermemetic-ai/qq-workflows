## Current deployment

The owner returned the session role to Claude at extra-high effort, initially Opus 5.5. Fable uses the same architect contract. The original Astra planner design below documents the previous deployment. The `--opus` installation retains its worker and ledger machinery. Astra high implements bounded assignments. The resumed Astra-medium advisor checks the architect’s evidence and writes the owner-facing reply. The architect resolves disputed facts, chooses the next step and keeps routine OpenSpec and delegation work internal.

# Adopt Astra as the T3 planner

## Why

The owner often accepts one result while asking for another pass on something else. They should be able to return to the thread, see who owes what and continue without repeating their brief.

## What changes

- New threads in the 3SEN, Infra and workflows projects default to Astra max. The planner works from the first ordinary message. A workflows one-off can finish with a plain answer.
- OpenSpec holds the agreed plan. The planner runs one uncapped goal per substantive segment and keeps track of outstanding outcomes. Ask where things stand to get one short list.
- The owner agrees to each new brief in ordinary chat. Each planner commissions visible T3 workers on its own host. Every worker runs on Astra high; implementation and previews carry an explicit 3,000,000-token goal as a runaway backstop.
- A separate Astra-medium writer composes every owner-facing reply from the planner’s draft and the conversation. It resumes with new material. The planner adds its own note below.
- New workflows threads on infer1 go live first, after infer1’s router can safely retire a drained app-server. The first one the owner uses is the live check: the planner shows a result, takes the owner’s critique and acts on it. Infra follows after Windows verification and a rollback rehearsal. Then migrate logic, visuals, models, interface, netcode, sound and training, taking the next drained thread each time; training waits until the owner returns to it. The owner pastes nothing.

## Capabilities

### Modified Capabilities

- `t3-openspec-architecture` gains configured Astra planning, same-host delegation, a resumed writer and staged handover.

## Impact and limits

Install the same gate on infer1’s `codex` and `codexComp`, and the laptop’s existing `codex`. Record account transitions when they occur. The usage thread, desktop Codex, native or cross-host delegation, new accounts and changes to account-selection policy are outside adoption. The existing Claude workflow and stock OpenSpec skills continue to operate.

This change captures the plan. Applying it requires a fresh request. Planner rules live in the planner profile; the owner's global instruction files are outside this change.
