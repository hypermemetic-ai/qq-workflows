# Adopt Astra as the T3 planner

## Why

In a long-running thread, the owner can accept one result, critique a second and leave a third with a worker. They should be able to return to that conversation and see who owes what, without reconstructing the plan or approving the same work twice.

## What Changes

- Start eligible primary T3 conversations on infer1 and the Windows laptop with the planner already available. New threads in the 3SEN, Infra and workflows projects default to Astra high. A workflows one-off can start and finish with a plain answer.
- Give the planner one uncapped goal per substantive segment. Keep the agreed plan in OpenSpec and a private record of outstanding outcomes. When the owner asks where things stand, show one short list.
- Show each new work brief on the phone and wait for the owner's agreement on that version. Use Sol high for research. Implementation and preview workers use Astra high with an explicitly requested 3,000,000-token goal as a runaway backstop.
- Have a separate Astra-medium writer compose every owner-facing reply from the conversation and the planner's draft. Resume it with new material each turn. The owner sees the writer’s words and then the planner’s own note.
- Transfer training first, then Infra, then 3SEN logic, visuals, models, interface, netcode and sound one at a time. Preserve the visible thread where possible, including its decisions, critiques and responsibility for incoming work. The operator handles the handover.

## Capabilities

### Modified Capabilities

- `t3-openspec-architecture` gains configured Astra planning, accountable dispatch, continued conversation and recoverable handover.

## Impact

Implementation would add a private T3 planner profile and installer, update the architect router and operations guide, and verify both hosts, both Codex instances and account transitions. The laptop company-instance setup needs an owner decision.

## Out of scope

This proposal authorizes planning artifacts only. Product changes in the target projects, desktop/native Codex adoption, changes to Claude's reply workflow, replacement of stock OpenSpec skills, account routing policy and OpenSpec semantics for the usage thread are outside the change. Any edit to the owner's machine instructions requires their exact-text approval or their own edit. Applying the change requires a fresh request.
