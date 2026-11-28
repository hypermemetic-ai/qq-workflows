# Tasks

## 1. The translation step

- [x] 1.1 Add `skills/t3-openspec-architect/references/plan-translation.md` with the brief from design.md; verify the file's brief matches design.md word for word
- [x] 1.2 Add the section "Fable's plans go through Astra" to `docs/t3-architect-instructions.md` as design.md gives it; verify it names the model, provider, effort, wait mode, the brief's file, the thread id passed to Astra, the reply's two parts and what the note answers, the "translate" trigger, what is not translated and what happens when Astra is unavailable
- [x] 1.3 Describe the step in `docs/t3-openspec.md` (what the owner sees, that it needs Codex enabled and signed in, that the default architect stays Opus); verify the doc no longer says the profile disables Codex
- [x] 1.4 Run the step from the written files alone on one real plan in the Fable architect thread; verify Astra read the thread's messages, the call fitted the 45-second wait, the reply is Astra's version unaltered with the child thread link and Fable's note, and the owner accepts it

## 2. The installer leaves Codex's enabled state alone

- [x] 2.1 In `scripts/install-t3-openspec.py`, stop `retire_codex` writing `enabled: false` while it still removes the retired installer's own Codex settings, and correct the module docstring; verify by the tests of 2.2
- [x] 2.2 Update `tests/t3-openspec-install-test.py`: a fresh install adds no Codex instance, an enabled Codex instance stays enabled with its configuration, a disabled one stays disabled, and the legacy migration still removes only owned settings; verify `/home/qqp/.local/bin/qq-job -- python3 tests/t3-openspec-install-test.py` passes
- [x] 2.3 Remove the "Codex provider is not disabled" check and the "Codex disabled" wording from `scripts/verify-t3-openspec.mjs`; verify its settings check no longer fails on this machine for Codex being enabled

## 3. The machine rule

- [x] 3.1 Add one line to "T3 delegates" in `/home/qqp/.claude/CLAUDE.md`: a Fable architect's plan translation goes to Astra (`gpt-6.2-astra`, Codex, medium) by standing rule of 2026-11-28; copy the file to the laptop as its header says; verify both copies are identical

## 4. Integration

- [x] 4.1 Run `openspec validate --all --strict` and the repository's test suite; verify both pass

## Workflow follow-up

- Sync the delta into `openspec/specs/t3-openspec-architecture/spec.md` and archive the change.
- Land by pull request and fast-forward the live checkout.
- In a fresh Fable thread, ask for a plan and check that the reply arrives translated.
