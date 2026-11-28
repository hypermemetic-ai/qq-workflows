# Spec Delta

## ADDED Requirements

### Requirement: Plan translation for a Fable architect
When the parent architect is Fable, a reply whose main content is a plan, design
or proposal for the engineer to judge SHALL reach the engineer as Astra's
plain-language version of it, word for word, followed by Fable's note on where
that version differs from what Fable meant. Astra SHALL work from Fable's text
and the conversation's messages, without the architect's reasoning or tool
calls, and SHALL restate without adding, dropping or judging content.

#### Scenario: Fable presents a plan
- **WHEN** a Fable architect's reply is mainly a plan, design or proposal for the engineer to judge
- **THEN** the reply shows Astra's version unaltered, marked as Astra's, with a link to the child thread that holds Fable's own text
- **AND** Fable's note below it gives each correction, or says there are none

#### Scenario: Astra cannot tell what a phrase means
- **WHEN** Astra cannot tell what part of Fable's text means
- **THEN** Astra quotes it under "Could not decode" rather than guessing
- **AND** Fable's note says what each quoted phrase means

#### Scenario: The plan leaves out something the conversation settled
- **WHEN** the engineer asked for something, or it was agreed in the conversation, and Fable's text leaves it out or contradicts it
- **THEN** Astra lists it under "Missing from the plan", apart from the restated plan, which stays faithful to Fable's text
- **AND** Fable's note answers each item: where the plan covers it, or what the plan should have said

#### Scenario: Astra cannot read the conversation
- **WHEN** Astra cannot read the conversation's messages
- **THEN** Astra says so in its first line and restates from Fable's text alone

#### Scenario: Astra's version says something Fable did not mean
- **WHEN** Astra's version differs in meaning from Fable's text
- **THEN** Fable states the difference in its note and leaves Astra's words unchanged

#### Scenario: The engineer asks for a translation
- **WHEN** the engineer says "translate" after a Fable reply that was not translated
- **THEN** that reply is translated and presented the same way

#### Scenario: The reply is not a plan
- **WHEN** a Fable architect's reply is a status report, a result or a short answer
- **THEN** it is sent as Fable wrote it, with no Astra call

#### Scenario: The architect is not Fable, or is a delegate
- **WHEN** the session runs another model, or is a delegated child task
- **THEN** no translation step runs

#### Scenario: Astra is unavailable
- **WHEN** the Codex provider or Astra cannot run the translation
- **THEN** Fable says so and sends its own text
- **AND** no other model is substituted

## MODIFIED Requirements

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
