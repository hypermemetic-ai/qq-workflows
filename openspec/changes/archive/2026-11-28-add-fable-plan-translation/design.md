# Design

## Context

See proposal.md for the motivation.

- The architect's rules reach every T3 Claude session through
  `docs/t3-architect-instructions.md`, appended to the system prompt. The
  skill `t3-openspec-architect` is loaded only on demand and its text can be
  lost in a compaction.
- `delegate_task` can start a child on another provider. In wait mode it
  returns the child's final text in the tool result, with a wait of at most
  45 seconds. A child starts with only its task text.
- T3's `t3_thread_read` has a "messages" view that returns a thread's user and
  assistant messages without reasoning or tool calls, up to 100 messages a call
  and 20,000 characters a message. Checked on 2026-11-28: an Astra child read
  its parent thread this way in one call, every message whole. The architect's
  thread id is `parentThreadId` in `orchestrator_capabilities`.
- Astra is `gpt-6.2-astra` on T3's `codex` provider instance.
- The installer sets `enabled: false` on the Codex instance each time it runs,
  and the verifier fails when Codex is enabled. On the owner's machine Codex is
  enabled today.
- Trial on 2026-11-28: one `delegate_task` call to Astra at medium reasoning
  effort, with the first version of the brief below, the owner's request and a
  600-word plan, returned a faithful 650-word plain version inside the 45-second wait. It
  flagged nothing as undecodable. That plan was not one of the unreadable ones,
  so the trial shows the mechanism, not how Astra handles a bad text. It ran
  before Astra was given the conversation.

## Goals / Non-Goals

**Goals:**

- The owner reads a Fable plan in plain language without a second request.
- A wrong translation does not pass unnoticed.
- No new tool, script or service.

**Non-Goals:**

- Making Fable the default architect.
- Astra judging the plan. Its "Missing from the plan" list checks the plan
  against the conversation and goes no further.
- Translating status reports or results unless the owner asks.

## Decisions

### The existing `delegate_task`, in wait mode

One call returns Astra's text. The call shows as a pill in the chat, and the
child thread keeps both Fable's text and Astra's answer, so the owner can read
the original and check that the copy in the reply is exact.

Alternatives: a script calling `codex exec` would be code to own and invisible
in T3. A Stop hook cannot add text to a reply.

### The reply is Astra's version plus Fable's note

The owner decided this on 2026-11-28, replacing the first sketch that showed
Fable's text and Astra's side by side. Fable rereads Astra's version and
writes the note, so the owner does not have to compare two long texts. It also
means Fable writes its plan once, as the task, instead of twice.

The note exists because a fluent restatement of an unclear text can be wrong
with confidence, and Astra's version is what the owner reads. Fable never edits
Astra's words: corrections go in the note, so the text marked as Astra's is
Astra's.

### Astra reads the conversation's messages

The owner decided this on 2026-11-28. The task holds the brief, the architect's
thread id and Fable's text. Astra reads the thread's messages itself, the
latest 30: what the owner said and what the owner was told, without reasoning
or tool calls. That is what the owner knows when reading the plan, so Astra
reads the plan as the owner would. Fable does not retype the owner's request.

Thirty messages bounds the cost of a long thread; older messages are left out.
A message over 20,000 characters arrives cut off, which is the reader's cap.
Astra runs in the parent's checkout and may look up a name there.

Alternatives: Fable pasting the owner's request into the task (the first
design) costs Fable output and gives Astra less than the owner has. Passing the
full activity, with reasoning and tool calls, would let Astra decode what the
owner cannot.

### Gaps are listed, not filled in

With the conversation in hand, Astra can see what the plan leaves out. The
owner pointed out that this may be exactly the plan's gap, so Astra must not
stay quiet about it. It must not write it into the restated plan either: the
owner would then read as Fable's plan something Fable did not plan. So the
restated plan stays faithful, and a separate list headed "Missing from the
plan" names what the owner asked for or the conversation agreed that the plan
leaves out or contradicts. It is a check against the conversation, not Astra's
opinion of the plan. Fable's note answers each item.

### A fixed brief in one file

`skills/t3-openspec-architect/references/plan-translation.md` holds the brief
Fable puts at the head of the task, so the wording is tuned in one place:

> You are translating, not reviewing. An architect wrote the plan below for the
> owner of the conversation in T3 thread `<thread id>`. First read that
> thread's messages with `t3_thread_read` (view "messages", the latest 30,
> `maxCharsPerItem` 20000). They are what the owner has said and been told; the
> plan is the architect's next message. If you cannot read the thread, say so
> in your first line and work from the plan alone.
>
> The owner reads on a phone and sometimes finds the architect's writing hard
> to follow. Rewrite the plan so it is understood on first read: plain words,
> full sentences, each term either explained or replaced with what it stands
> for. Keep every decision, reason, risk, question and step, in the same order.
> Add nothing, drop nothing, give no opinion of the plan.
>
> After the rewritten plan, add these lists when they have entries. "Could not
> decode": phrases whose meaning you cannot tell, quoted, not guessed at.
> "Missing from the plan": what the owner asked for, or what was agreed in the
> conversation, that the plan leaves out or contradicts.
>
> You may look in the repository to resolve a name; change no files and start
> no agents. Reply in Markdown with the rewritten plan and the lists only.

The rule itself goes in `docs/t3-architect-instructions.md`, because that file
is in every session's system prompt and survives compaction. The brief stays
out of it: it would add a paragraph to every Opus session and delegate that
never uses it.

### The rule's text

A new section in the instructions, in substance:

> **Fable's plans go through Astra.** When you are Fable and the parent
> architect, a reply that is mainly a plan, design or proposal for the owner to
> judge is not sent as you wrote it. Send your text and your thread's id to
> Astra (`gpt-6.2-astra` on the Codex provider, medium reasoning effort) with
> one `delegate_task` call in wait mode, under the brief in the skill's
> `references/plan-translation.md`. Reply with Astra's version, word for word,
> under a line that says it is Astra's and links the child thread. Below it
> write your note: where Astra's version differs from what you meant, what each
> phrase it could not decode means, your answer to each thing it found missing,
> or "no corrections". When the owner says
> "translate", do this for your previous message. Status reports, results and
> short answers go out as you wrote them. If Codex or Astra is unavailable, say
> so and send your own text.

The trigger is the reply's content, judged by Fable. The owner's "translate"
covers the cases Fable judges wrongly and the unreadable messages that are not
plans.

### Medium reasoning effort

Medium is what the trial ran and it fitted the wait. Reading the thread adds a
tool call to Astra's turn, so the fit is to be checked again in task 1.4. If a
call outlasts the wait, Fable collects the result as the tool's reply directs and does not send
the plan untranslated.

### The installer leaves Codex's enabled state alone

`retire_codex` keeps removing the settings the retired Codex installer owned
and stops writing `enabled: false`. The verifier drops its "Codex is not
disabled" check. The installer does not enable Codex either: on a machine where
Codex is off, the step reports Astra unavailable and Fable sends its own text.

Alternative: have the installer enable Codex. Rejected: whether Codex is signed
in on a machine is the owner's doing, and the installer preserves other
providers as it finds them.

## Risks / Trade-offs

- [Astra's version is wrong and Fable's check misses it] → Fable's original
  stays one tap away in the linked child thread; the owner can ask for it.
- [Astra shortens the plan and drops a decision] → the brief says to keep every
  decision, reason, risk, question and step; Fable's note names anything
  missing. If it recurs, tune the brief.
- [Astra writes a gap into the restated plan instead of the list] → Fable's
  note says so; if it recurs, tune the brief.
- [Astra turns "Missing from the plan" into a review of the plan] → the brief
  limits the list to what the conversation asked for or agreed.
- [Fable applies the step to every reply, or never] → the rule names what is and
  is not a plan; the owner's "translate" is the manual trigger.
- [Each plan adds a wait of up to about a minute and a child thread] → accepted
  for planning replies only.
- [Running threads don't have the rule] → it reaches new threads once the live
  checkout is updated.
- [The installer's other defaults (display name, binary path, compaction
  window, text generation model) differ from the owner's machine today] → not
  touched by this change; noted so nobody reruns the installer there expecting
  no effect.

## Migration Plan

Land by pull request, then fast-forward the live checkout
(`/home/qqp/.projects-qq-ssd/qq-workflows-live`). The instructions and skill are
links into it, so new threads get the rule without running the installer.
Rollback: revert the commit and fast-forward again.
