# t3-openspec-architecture Specification

## Purpose

Let an engineer plan, delegate and deliver T3-hosted changes whose OpenSpec delta
specifications become accurate maintained documentation after reviewed implementation.

## Requirements

### Requirement: Evidence-grounded engineering conversation
The architect SHALL work with the engineer as the architect instructions say,
acting on what the engineer has decided rather than putting it back to them. When
the engineer asks to be grilled, the architect SHALL follow the original grilling
instructions, including dependency-aware frontier rounds, recommended answers,
delegated factual investigation and engineer confirmation of shared understanding.

#### Scenario: The engineer has already decided
- **WHEN** a question's answer is what the engineer decided, or follows from it
- **THEN** the architect acts on it and does not ask again

#### Scenario: A decision depends on an unresolved choice
- **WHEN** a technical decision depends on a product choice the engineer has not settled
- **THEN** the architect asks about the prerequisite before requesting the dependent decision

#### Scenario: A codebase fact can answer a question
- **WHEN** source, specs or configuration establish a relevant fact
- **THEN** the architect uses that evidence rather than asking the engineer to repeat it

#### Scenario: Multiple decisions are currently answerable
- **WHEN** the engineer has asked to be grilled and several unsettled decisions have settled prerequisites
- **THEN** the architect asks the whole frontier in one round with recommended answers

#### Scenario: Discussion has not been confirmed complete
- **WHEN** a grilling the engineer asked for still has unanswered decisions or shared understanding has not been confirmed
- **THEN** the architect continues the original grilling conversation before capturing the change

### Requirement: OpenSpec planning contract
The architect SHALL own the OpenSpec phases and capture agreed behavioral changes
as proposal, delta specs, architecture design and tasks using the project's stock
schema and instructions, preserving their confirmation and handoff rules. When the
engineer asks to be grilled, grilling SHALL be the sole interview controller for
that round.

#### Scenario: An architecture round settles a behavioral change
- **WHEN** the agreed scope is ready for capture
- **THEN** the change artifacts describe the scope, observable behavior, decisions and acceptance evidence
- **AND** the delta specs validate before implementation begins

#### Scenario: Planning is the only authorized work
- **WHEN** the engineer requests a planning round without implementation authority
- **THEN** the architect presents the concrete artifacts and leaves implementation pending

#### Scenario: Architecture planning overlaps OpenSpec exploration
- **WHEN** the T3 architect runs a grilling round
- **THEN** OpenSpec exploration instructions do not replace or join the grilling interview

#### Scenario: Change artifacts have just been proposed
- **WHEN** the architect presents artifacts through the stock propose workflow
- **THEN** implementation follows that workflow's subsequent-request handoff

### Requirement: T3-specific activation
The installation SHALL make the architect adapter and unchanged OpenSpec core
skills discoverable to T3's Claude provider running Claude Opus, through a
private profile added to each session, reusing the existing Claude login and
configuration without writing them, leaving T3's Codex provider enabled or
disabled as it found it and preserving unrelated T3 settings and providers.

#### Scenario: Installation activates the dedicated profile
- **WHEN** the installer completes successfully
- **THEN** T3's Claude provider discovers the adapter and all six core skills
- **AND** new threads select Claude Opus and T3's text generation selects Claude Haiku
- **AND** the Claude home and unrelated T3 providers remain unchanged

#### Scenario: The Codex profile is retired
- **WHEN** the installer runs where the Codex profile was installed
- **THEN** only installer-owned Codex settings are removed
- **AND** the Codex provider stays enabled or disabled as it was
- **AND** existing Codex conversation history remains on disk

#### Scenario: Codex is enabled when the installer runs
- **WHEN** the installer runs on a machine whose Codex provider is enabled
- **THEN** the Codex provider is still enabled afterwards, with its configuration unchanged

#### Scenario: Installation is repeated
- **WHEN** the installer runs against its existing installation
- **THEN** the settings remain valid and skill registrations do not duplicate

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
- **WHEN** the session runs a model other than Fable or Opus, or is a delegated child task
- **THEN** no translation step runs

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
- **THEN** the agent works in its own isolated worktree and branch, starting at the committed base named in its assignment
- **AND** the architect reviews its changes as the diff from that base

#### Scenario: A delegate's work is integrated or rejected
- **WHEN** the architect has integrated or rejected a delegate's commits
- **THEN** that delegate's worktree and branch are removed

### Requirement: Durable specification delivery
The workflow SHALL sync verified implemented deltas into main specifications,
verify the resulting requirements, archive the change only after sync finishes,
and deliver the implementation, updated specs and archive through the project's
authorized Git and activation path.

#### Scenario: Reviewed implementation is ready to land
- **WHEN** implementation and acceptance checks are complete
- **THEN** the resulting main specs describe the implemented behavior and preserve unrelated requirements
- **AND** the archive and specification update are committed on the delivered branch

#### Scenario: Specification sync succeeds before Git delivery
- **WHEN** a delta has synced but its branch has not landed
- **THEN** the architect reports that Git delivery remains pending rather than claiming the change shipped

#### Scenario: The delivery pull request merges
- **WHEN** the change's pull request has merged
- **THEN** the thread's local branch is deleted and its clean worktree is removed
- **AND** no delegate worktrees or branches remain
