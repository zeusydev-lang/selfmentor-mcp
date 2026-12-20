# mcp-server Specification

## Purpose

Defines how the knowledge store is exposed to the learner's own Claude: a local stdio MCP server whose tools return structured JSON and which never calls an LLM itself.

## Requirements

### Requirement: Local stdio server
The server SHALL run as a local process over the MCP stdio transport and offer exactly six tools: `search_knowledge`, `save_concept`, `add_note`, `get_quiz`, `submit_quiz_result` and `record_recall`. It MUST NOT open a network listener.

#### Scenario: Tools listed
- **WHEN** an MCP client connects over stdio and lists tools
- **THEN** it sees those six tools, each with a description, an input schema and an output schema

### Requirement: Structured results
Every tool SHALL return a structured JSON object, never free text alone. Each tool's output SHALL follow a declared output schema.

#### Scenario: Structured success
- **WHEN** any tool call succeeds
- **THEN** the result carries structured content that matches the tool's output schema

### Requirement: Structured errors
A tool call that fails because of the caller's input or a missing record SHALL return an MCP error result whose content is a JSON object with `code`, `message` and, where relevant, `field` or `details`. The codes are `invalid_input`, `missing_sources`, `out_of_scope`, `duplicate_concept`, `possible_duplicate`, `concept_not_found`, `question_not_found` and `storage_unavailable`.

#### Scenario: Input error
- **WHEN** `save_concept` is called with a note that has no sources
- **THEN** the result is marked as an error and its JSON has code `missing_sources` and a plain-language message

#### Scenario: Error with details
- **WHEN** `save_concept` returns `possible_duplicate`
- **THEN** the error JSON's `details` lists the candidate concepts

### Requirement: Database configuration
The server SHALL read the Postgres connection string from `DATABASE_URL`, taken from the environment or from a `.env` file. When the database is not configured or cannot be reached, tool calls MUST fail with code `storage_unavailable`, and the message MUST NOT include the password.

#### Scenario: Database down
- **WHEN** Postgres is stopped and `search_knowledge` is called
- **THEN** the tool returns an error with code `storage_unavailable` whose message does not include the password

### Requirement: No LLM calls
The server MUST NOT call any LLM or AI service. Summaries, note drafts, quiz questions, grading and scope judgments come from the calling client.

#### Scenario: No AI dependency
- **WHEN** the server's installed runtime dependencies are listed
- **THEN** none of them is an LLM provider SDK

### Requirement: Single user
Phase 1 SHALL serve one learner with no authentication. All concepts and progress belong to that learner.

#### Scenario: No credentials needed
- **WHEN** a client calls any tool without credentials
- **THEN** the call is handled normally
