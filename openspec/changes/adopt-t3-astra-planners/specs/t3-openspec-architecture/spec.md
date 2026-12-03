## MODIFIED Requirements

### Requirement: T3-specific activation
The Claude architect installation SHALL make the architect adapter and unchanged OpenSpec core
skills discoverable to T3's Claude provider running Claude Opus, through a
private profile added to each session, reusing the existing Claude login and
configuration without writing them, leaving T3's Codex provider enabled or
disabled as it found it and preserving unrelated T3 settings and providers.

#### Scenario: Installation activates the dedicated profile
- **WHEN** the installer completes successfully
- **THEN** T3's Claude provider discovers the adapter and all six core skills
- **AND** new threads inheriting the environment default select Claude Opus and T3's text generation selects Claude Haiku
- **AND** the Claude home and unrelated T3 providers remain unchanged

#### Scenario: The Codex profile is retired
- **WHEN** the installer runs where the Codex profile was installed
- **THEN** only installer-owned Codex settings are removed
- **AND** the Codex provider stays enabled or disabled as it was
- **AND** existing Codex conversation history remains on disk

#### Scenario: Codex is enabled when the installer runs
- **WHEN** the Claude installer runs on a machine whose Codex provider is enabled without a retired profile to migrate
- **THEN** the Codex provider is still enabled afterwards, with its configuration unchanged

#### Scenario: Installation is repeated
- **WHEN** the installer runs against its existing installation
- **THEN** the settings remain valid and skill registrations do not duplicate

#### Scenario: A project adopts the Astra planner on either host
- **WHEN** the planner profile is installed for the in-scope projects
- **THEN** new threads there default to `gpt-6.2-astra` with high reasoning effort
- **AND** both the routed `codex` and explicitly selected `codexComp` instances receive the same owned launch instruction
- **AND** Claude sessions, unrelated settings, credentials and native desktop Codex retain their own configuration

#### Scenario: An account switch overlaps installation or rollback
- **WHEN** adoption writes settings on a host running codex-route
- **THEN** the write takes the router's exclusive lock before reading and merging, and rollback removes or restores only the owned revisions
- **AND** after normal shared-server release, a resumed T3 turn exhibits the gate and the same warm writer across each direction of the switch

### Requirement: Astra writes every Fable and Opus architect reply
When the parent architect is Fable or Opus, every reply to the engineer SHALL reach
the engineer in Astra's words, followed by the architect's own short note. Astra SHALL
work from the architect's draft and the conversation's messages, without the architect's
reasoning or tool calls, and SHALL distinguish its advice from the architect’s claims and work.

#### Scenario: The parent architect replies to the engineer
- **WHEN** Fable or Opus sends any reply, including a plan, question, status report, result or acknowledgment
- **THEN** the reply shows Astra's version unaltered, marked as Astra's, with a link to the architect's saved draft
- **AND** the architect adds its own note below, with room for a correction, caveat or observation about the wording, or says it has no corrections

#### Scenario: The architect continues a conversation
- **WHEN** another Fable or Opus reply is ready in the same parent thread
- **THEN** the helper resumes that thread’s Codex session with new messages and the current draft
- **AND** a different parent thread gets a separate session

#### Scenario: Astra translates Fable
- **WHEN** Astra writes its version of a Fable reply
- **THEN** it decides what leads, the order, the length and what to leave out
- **AND** it keeps what helps the engineer understand or act on the reply, preserves its meaning and adds no design of its own

#### Scenario: Astra reviews Opus
- **WHEN** Opus sends a reply
- **THEN** Astra reviews the reasoning as it rewrites and may recommend any improvement, including replacing a proposed plan
- **AND** Astra identifies its own advice and accurately reports what Opus proposed, observed or did
- **AND** Opus addresses substantive advice in its closing note and retains responsibility for decisions, execution, verification and oversight

#### Scenario: The advisor acts only through its reply
- **WHEN** Astra prepares either kind of reply
- **THEN** the workflow helper supplies messages from the parent thread and Astra contributes text only

#### Scenario: Astra leaves out something the engineer needs
- **WHEN** Astra's version omits part of the architect's text that the engineer needs to understand or act on the reply
- **THEN** the architect's note restores it and leaves Astra's words unchanged

#### Scenario: Astra cannot tell what a phrase means
- **WHEN** Astra cannot tell what part of the architect's text means, and the meaning would change the engineer's understanding or next step
- **THEN** Astra says in its message what is unclear rather than guessing
- **AND** the architect's note says what was meant

#### Scenario: The reply leaves out something the conversation settled
- **WHEN** the engineer asked for something, or it was agreed in the conversation, and the architect's text leaves it out or contradicts it in a way that would change the engineer's understanding or next step
- **THEN** Astra says so in its message
- **AND** the architect's note answers it: where the reply covers it, or what the architect meant

#### Scenario: Astra cannot read the conversation
- **WHEN** Astra cannot read the conversation's messages
- **THEN** Astra says so briefly and works from the architect's text alone

#### Scenario: Astra's version says something the architect did not mean
- **WHEN** Astra's version misstates what the architect meant
- **THEN** the architect states the difference in its note and leaves Astra's words unchanged

#### Scenario: The brief needs changing
- **WHEN** the brief Astra receives is to be changed
- **THEN** Astra is asked to write the new brief
- **AND** no rule about order, length or layout is added to it

#### Scenario: The engineer asks for a translation
- **WHEN** the engineer says "translate" after a Fable or Opus reply that was not translated
- **THEN** that reply is translated and presented the same way

#### Scenario: Other models and delegated tasks
- **WHEN** the session is a delegated child task, or runs a model other than Fable or Opus outside the eligible Astra planner role
- **THEN** no translation step runs for that session

#### Scenario: Astra is unavailable
- **WHEN** the Codex provider or Astra cannot run the translation
- **THEN** the architect says so and sends its own text
- **AND** no other model is substituted

### Requirement: Autonomous workers with architect review
The architect SHALL assign research agents factual prerequisites and implementation
agents bounded code tasks, review their evidence or changes, and own OpenSpec
state. Independent implementation agents SHALL use separate worktrees; accepted
commits SHALL be integrated sequentially.

#### Scenario: Independent tasks run concurrently
- **WHEN** multiple workers implement independent tasks
- **THEN** each receives a distinct worktree and a bounded contract
- **AND** the architect alone updates shared progress and integrates their commits

#### Scenario: A worker reports completion
- **WHEN** an implementer returns its commits and verification
- **THEN** the architect checks the diff and evidence against the change before accepting it

#### Scenario: Grilling needs a discoverable fact
- **WHEN** a frontier question depends on an unknown codebase fact
- **THEN** a research agent investigates without modifying project files and returns source evidence and uncertainty
- **AND** the architect continues questions whose prerequisites are already settled

#### Scenario: An implementation task is delegated
- **WHEN** the architect dispatches a task from the stock apply workflow
- **THEN** the worker implements the assignment and returns results without running parent OpenSpec workflows or updating shared task progress

#### Scenario: An implementation agent starts
- **WHEN** the architect dispatches an implementation task
- **THEN** the agent works in its own isolated worktree and branch, after verifying a clean checkout at the committed base named in its assignment
- **AND** the architect reviews its changes as the diff from that base

#### Scenario: A delegate's work is integrated or rejected
- **WHEN** the architect has integrated or rejected a delegate's commits
- **THEN** that delegate's worktree and branch are removed

#### Scenario: A newly dispatched worktree is dirty or has a different head
- **WHEN** the worker checks the worktree before its first edit and either check fails
- **THEN** it stops and reports branch, HEAD and working changes
- **AND** the architect preserves the state and corrects the checkout or redispatches without resetting it

#### Scenario: An authorized successor resumes preserved work
- **WHEN** a worker continues a returned assignment on its preserved checkout
- **THEN** it verifies the worktree, branch, HEAD and changes against the handback and original base
- **AND** the architect reviews the entire original-base-to-final-head diff before acceptance

## ADDED Requirements

### Requirement: Default planner role in primary T3 conversations
A primary top-level T3 conversation actually running Astra on either configured Codex instance SHALL use the planner by default on both hosts. Eligibility SHALL be resolved once per conversation and again after planner compaction, with verified environment, thread, native role, model, lineage and migration boundary.

#### Scenario: Ordinary first message in a new thread
- **WHEN** the owner starts an eligible post-cutover thread and asks an ordinary first question
- **THEN** the planner answers through its writer without a starter, pasted instructions or registration
- **AND** a plain workflows one-off can end with the conversational answer, without an OpenSpec change or segment goal

#### Scenario: A pre-cutover thread resumes
- **WHEN** an existing thread resumes with no migration row or an unmigrated row
- **THEN** its incumbent retains responsibility until an explicit cutover
- **AND** a rehearsal allows reconstruction without operational dispatch or project edits

#### Scenario: Excluded or unverified identity
- **WHEN** the session is the excluded usage ID, a fork, a local or linked delegate, a native child, outside T3, on a different model or instance, or its eligible role cannot be verified
- **THEN** it uses its ordinary role or assigned child contract without planner goals or a planner writer
- **AND** the usage thread requires no OpenSpec semantics

### Requirement: Planner segments and outstanding outcomes
The planner SHALL use OpenSpec as the plan of record, keep one uncapped Codex goal per substantive segment and retain one durable row per independently reviewable outcome. Only the responsible parent SHALL update decisions and dispositions.

#### Scenario: Feedback covers two outcomes
- **WHEN** the owner accepts one result and asks for a revision to another
- **THEN** the planner records the authority, revision, next actor and action for each, preserves the other open rows and acts on all ready work each substantive turn
- **AND** a request for status returns one short list of outcomes, status and who acts next

#### Scenario: A segment reaches a handoff
- **WHEN** the parent has posted a genuinely required owner question or only registered managed dependencies remain after all available results and independent work
- **THEN** it records the question or each outstanding task, wake and next action, verifies the segment endpoint and leaves the overall request open
- **AND** on answer, wake or compaction it restores obligations, applies each result once and avoids asking again for an existing decision

#### Scenario: Pause, incompatible goal or explicit replacement
- **WHEN** a matching goal exists, priority is ambiguous or work stops
- **THEN** the planner reuses a matching unfinished goal, resolves incompatible priority with the owner, or records the owner's scoped stop, replacement or pause while preserving outstanding work
- **AND** it reports a limit or genuine blocked state with evidence, unmet criteria and recoverable state

### Requirement: Owner approval and recoverable commissioning
The planner SHALL present every new research, implementation or preview brief and obtain owner-originated agreement bound to its exact displayed version before dispatch. The stock proposal handoff SHALL require a fresh apply request. The planner SHALL preserve authority for in-scope repairs and steers.

#### Scenario: Approval arrives through different routes
- **WHEN** the same “yes” arrives as an owner chat message, a structured response, or agent correspondence
- **THEN** only verified owner origin tied to the displayed version grants authority
- **AND** an MCP answer projected as a server-created user message, a forwarded message, or an answer of unknown provenance cannot grant authority on those fields alone
- **AND** the planner asks in ordinary chat when provenance is unresolved and requests agreement again only for a new piece or changed authority

#### Scenario: Approved brief is dispatched
- **WHEN** the owner agrees to the displayed brief and any required apply handoff
- **THEN** the planner dispatches a visible T3 child with that brief, target host's installed worker-contract path and revision
- **AND** research uses Sol high and returns source evidence
- **AND** implementation and preview use Astra high and an explicit one-goal, 3,000,000-token runaway backstop
- **AND** a limited worker reports verified progress, unmet criteria and preserved checkout without claiming the unfinished endpoint

#### Scenario: A dispatch reply is lost or a new parent takes over
- **WHEN** T3 may have accepted a dispatch but the parent has no response
- **THEN** the previously persisted brief version, approval, payload, caller identity and stable clientRequestId identify the dispatch intent
- **AND** the original caller retries only with the same ID and payload, and a successor reconciles T3's receipt and task before sending anything for that intent
- **AND** the resulting worker and disposition occur once, including after a duplicated wake

#### Scenario: A worker returns a preview or decision report
- **WHEN** the assigned preview or decision endpoint passes
- **THEN** the parent verifies the actual artifact against the original reference or checks the decision evidence and preserved checkout
- **AND** presents the preview or decision to the owner before costly dependent work, retaining the artifact and leaving unfinished implementation open

### Requirement: Resumed writer for every Astra planner reply
Every owner-facing planner reply SHALL be written by a separate resumed text-only Astra-medium session for that parent. The planner SHALL supply attributed conversation history and evidence, link its saved draft, post the credited writer's words verbatim and append its own short note addressing omissions, corrections and material advice.

#### Scenario: The first words the owner sees
- **WHEN** the planner sends a preamble, progress update, question, brief, result, status or acknowledgement
- **THEN** the writer composes that message before it appears to the owner and the planner adds its own note underneath
- **AND** the displayed brief identifies the version the planner endorses

#### Scenario: The same owner thread continues
- **WHEN** another reply is due after a bounded initial seed
- **THEN** the verified writer UUID resumes with new exchanges, changed records and the draft with its pending question, scoped approval and relevant revision
- **AND** verified cursor and result state advance together, and the writer uses the selected instance's explicitly resolved CODEX_HOME

#### Scenario: The writer context is incomplete or interrupted
- **WHEN** history is unavailable, a draft is retried, a saved anchor diverges or an append is uncertain
- **THEN** the workflow identifies missing context, preserves a verified cursor, reuses a known identical result or performs one bounded reseed for uncertain session state as applicable
- **AND** planner compaction alone leaves the writer warm
- **AND** an unavailable writer retains a retryable draft and surfaces the availability failure

### Requirement: Single-owner handover on both hosts
The migration operator SHALL transfer training first, Infra second and the remaining six 3SEN conversations individually, preserving owner context, authority and one accountable receiver for each result without asking the owner to paste a handoff.

#### Scenario: Training takes the direct route
- **WHEN** the incumbent and operator establish a safe boundary for training
- **THEN** the successor presents a result, takes the owner's critique and carries it forward without asking for a recap or repeat approval
- **AND** that single continuity check permits direct promotion to live

#### Scenario: A result intervenes during rehearsal or rollback
- **WHEN** transferring Infra or any remaining long-running thread
- **THEN** the operator rehearses one intervening result and a rollback, reconciles arrivals against the checkpoint, and verifies one disposition under whichever parent takes over
- **AND** same-ID cutover requires drained children and reconciled queues, requests, goal and wakes
- **AND** when draining is impractical the incumbent remains receiver and forwards identified results until acknowledged by the successor
- **AND** restoring ownership and prior settings preserves intervening messages, approvals, open work, receipts and the existing checkout
