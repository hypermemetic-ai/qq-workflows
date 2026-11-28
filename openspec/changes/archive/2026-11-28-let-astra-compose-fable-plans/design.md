# Design

## Context

See proposal.md. Three trials ran on 2026-11-28 in T3 thread
`mcp:4b43a6bd-cbfb-4cee-9c3b-1e2423be2502`, on one test plan of about 500
words, each one `delegate_task` call to Astra at medium effort inside the
45-second wait:

1. The first brief ("same order", "add nothing, drop nothing"): a paraphrase
   as long as the plan. The owner rejected it.
2. A brief by Fable that left the composition to Astra: about half the length,
   led by what the owner would see.
3. A brief Astra wrote for itself on the owner's instruction: the same quality,
   and Astra also told the owner the thread was a test. The owner accepted it.

## Decisions

- **Astra writes the brief.** The owner asked for it, and the trial under
  Astra's brief was at least as good as under Fable's. The reference file says
  so above the brief, so that a later architect asks Astra for a new one and
  does not add shape rules.
- **No fixed lists.** The brief Astra wrote folds them into the message: it
  says what is unclear when that would change the owner's decision. A gap that
  would not change the decision is not reported.
- **Fable's note covers cuts.** Astra may now leave things out, so the check
  that nothing needed was lost moves to Fable: the note restores what the
  owner needs to judge the plan. Cuts that don't matter are not listed.

## Risks

- Astra may cut something the owner needed. Fable reads Astra's version
  against its own text before replying; the full text stays in the child
  thread.
- Astra reads the thread and may comment on it beyond the plan (trial 3's
  first line). That is allowed while the meaning of the plan stays exact.
