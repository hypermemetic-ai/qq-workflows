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
skills discoverable to T3's Claude provider through a
private profile added to each session, reusing the existing Claude login and
configuration without writing them, leaving T3's Codex provider enabled or
disabled as it found it and preserving unrelated T3 settings and providers.

#### Scenario: Installation activates the dedicated profile
- **WHEN** the installer completes successfully
- **THEN** T3's Claude provider discovers the adapter and all six core skills
- **AND** new managed threads select `gpt-6.3-astra` on Codex and T3's text generation selects Claude Haiku
- **AND** the Claude home and unrelated T3 providers remain unchanged

#### Scenario: Delegation from a long-running thread
- **WHEN** an existing lead receives the changed delegation policy
- **THEN** new worker and independent review assignments use Astra 6.3 on Codex
- **AND** the lead keeps its existing role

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
Opus and Fable SHALL share the same architect role. Astra at high effort SHALL write the owner's messages and independently review consequential plans from the owner's perspective. The architect SHALL retain responsibility for execution, verification and technical decisions.

#### Scenario: A plan may pursue the wrong outcome
- **WHEN** the architect is about to commit a consequential assignment or another costly iteration
- **THEN** Astra reviews the proposed direction against the owner's own words, including earlier relevant messages in this parent thread
- **AND** it can privately challenge the direction or request verification of a disputed factual premise before the architect acts

#### Scenario: A choice belongs to the owner
- **WHEN** a material preference remains open and guessing it risks meaningful rework or a different outcome
- **THEN** Astra can write one owner-facing question clarifying the consequence
- **AND** the architect can recover a missing answer or deliver the question and continue independent work
- **AND** settled choices carry forward unless the owner reopens them

#### Scenario: The advisor identifies a process problem
- **WHEN** the advisor has evidence of a repeatable problem that costs the owner time, visibility or control, or the owner asks it to file a case
- **THEN** it can submit a private finding alongside the usual decision or owner message, through the configured Workflows inbox
- **AND** delivery can retry independently of the architect, while Workflows investigates the evidence and decides whether the method needs changing

#### Scenario: The architect continues a conversation
- **WHEN** an owner-facing reply is needed, including a question, result or progress update
- **THEN** the architect delivers Astra’s words verbatim, returning any needed correction privately
- **AND** the helper retains thread-specific owner history across resumes and isolates the advisor from worker traffic and technical workflow packets

#### Scenario: A technical check remains inconclusive
- **WHEN** the architect has checked the disputed fact and chooses an authorized reversible step
- **THEN** Astra describes the decision and any uncertainty that affects the owner

#### Scenario: Astra is unavailable
- **WHEN** delivery fails
- **THEN** the architect retains the draft, retries the helper and routes any persistent repair privately

#### Scenario: An ordinary steer goes to a worker
- **WHEN** a worker receives routine direction within the agreed task
- **THEN** neither the worker nor the architect needs an additional advisor review for that steer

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
