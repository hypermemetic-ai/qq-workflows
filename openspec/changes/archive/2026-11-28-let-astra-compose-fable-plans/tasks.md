# Tasks

## 1. Astra composes the message

- [x] 1.1 Have Astra write its own brief, from the owner's words and the two earlier trials; put it in `skills/t3-openspec-architect/references/plan-translation.md` word for word, with a note above it that Astra writes the brief and that no shape rules are added
- [x] 1.2 Run the test plan under Astra's brief; verify the call fits the 45-second wait and the owner accepts the result (accepted 2026-11-28)
- [x] 1.3 In `docs/t3-architect-instructions.md`, change what Fable's note covers: differences in meaning, anything cut that the owner needs, an answer to anything Astra says is unclear, or "no corrections"
- [x] 1.4 In `docs/t3-openspec.md`, describe the step as it now works: Astra composes the message, no fixed lists, Astra wrote its brief

## 2. Integration

- [x] 2.1 Run `openspec validate --all --strict` and the repository's test suite; verify both pass

## Workflow follow-up

- Sync the delta into `openspec/specs/t3-openspec-architecture/spec.md` and archive the change.
- Land by pull request and fast-forward the live checkout.
- Copy the instructions and the skill folder to the laptop's profile.
