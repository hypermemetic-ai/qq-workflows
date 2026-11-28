# Spec Delta

## MODIFIED Requirements

### Requirement: Plan translation for a Fable architect
When the parent architect is Fable, a reply whose main content is a plan, design
or proposal for the engineer to judge SHALL reach the engineer as Astra's own
writing of it, word for word, followed by Fable's note on where that version
differs from what Fable meant. Astra SHALL work from Fable's text and the
conversation's messages, without the architect's reasoning or tool calls,
SHALL compose the message itself and SHALL keep the plan's meaning exact.

#### Scenario: Fable presents a plan
- **WHEN** a Fable architect's reply is mainly a plan, design or proposal for the engineer to judge
- **THEN** the reply shows Astra's version unaltered, marked as Astra's, with a link to the child thread that holds Fable's own text
- **AND** Fable's note below it gives each correction, or says there are none

#### Scenario: Astra composes the message
- **WHEN** Astra writes its version of a plan
- **THEN** it decides what leads, the order, the length and what to leave out
- **AND** it keeps what helps the engineer judge the plan, changes none of the plan's meaning and adds no design of its own

#### Scenario: Astra leaves out something the engineer needs
- **WHEN** Astra's version omits part of Fable's text that the engineer needs to judge the plan
- **THEN** Fable's note restores it and leaves Astra's words unchanged

#### Scenario: Astra cannot tell what a phrase means
- **WHEN** Astra cannot tell what part of Fable's text means, and the meaning would change the engineer's decision
- **THEN** Astra says in its message what is unclear rather than guessing
- **AND** Fable's note says what was meant

#### Scenario: The plan leaves out something the conversation settled
- **WHEN** the engineer asked for something, or it was agreed in the conversation, and Fable's text leaves it out or contradicts it in a way that would change the engineer's decision
- **THEN** Astra says so in its message
- **AND** Fable's note answers it: where the plan covers it, or what the plan should have said

#### Scenario: Astra cannot read the conversation
- **WHEN** Astra cannot read the conversation's messages
- **THEN** Astra says so briefly and works from Fable's text alone

#### Scenario: Astra's version says something Fable did not mean
- **WHEN** Astra's version differs in meaning from Fable's text
- **THEN** Fable states the difference in its note and leaves Astra's words unchanged

#### Scenario: The brief needs changing
- **WHEN** the brief Astra receives is to be changed
- **THEN** Astra is asked to write the new brief
- **AND** no rule about order, length or layout is added to it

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
