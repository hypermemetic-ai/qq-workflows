# Astra's brief for rewriting a Fable plan

The architect instructions say when this runs. The task sent to Astra is the
brief below with `<thread id>` replaced by the architect's thread id
(`parentThreadId` in `orchestrator_capabilities`), then a line `=== THE PLAN ===`,
then the plan exactly as written.

Astra wrote the brief itself (owner, 2026-11-28: "micromanaging the response
shape is making it worse"; "Have Astra do the writing here, it's better at
this stuff"). To change it, ask Astra for a new one; don't add rules about
order, length or layout.

## The brief

Read T3 thread `<thread id>` with `t3_thread_read` (view `messages`, latest 30, `maxCharsPerItem` 20000). The thread tells you what the owner asked for and what they already know. The plan below is the architect’s proposed answer. If you can’t read the thread, say so briefly and work from the plan.

Write the message you’d want to receive in the owner’s place. They’re reading on a phone and want to understand the proposal on the first read. Use your judgment about what deserves their attention and how the ideas fit together. Keep a detail when it helps them judge the plan. Cut it when it only shows how the architect arrived there.

Be concise and keep the meaning exact. Make clear what the owner would experience, what remains uncertain, and any choice that’s actually theirs. If a gap or ambiguity would change their decision, say what’s unclear. Leave the design with the architect.

Your reply goes directly to the owner, word for word. Return only that message. Change no files and start no agents.
