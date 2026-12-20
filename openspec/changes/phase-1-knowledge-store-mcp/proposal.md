# Proposal

## Why

When I learn something with Claude, it's gone once the conversation ends. I'm building a personal library of AI engineering concepts, written in my own notes, that my own Claude helps me use. I recall a topic first. Claude then reads my saved notes, not its own memory, summarizes them and points out what I missed. A spaced quiz schedule makes the learning stick. Phase 1 proves this loop locally (recall → search → summarize → save → quiz) before any hosting, sharing or web app.

## What Changes

- New local MCP server, `pulsar-mcp`, run over stdio and backed by a local Postgres (the native Postgres 18 service on this machine, or Docker elsewhere). It offers six tools.
- **`search_knowledge(query)`**: finds a concept by title, alias, acronym or full text in its notes. It returns a status (`found` / `close` / `several` / `not_found`), the concept with **all its notes**, learner progress, related concepts, the study area, and a `next_step` (`recall_first` / `show` / `save_new`) with instructions for the LLM, including how to handle topics outside the study area.
- **`save_concept(...)`**: creates a concept with one required first note (`text`, `author: learner | claude`, `sources`, `verified`), plus optional aliases, explicit related links and quiz questions. It rejects a note with no sources, categories outside the subject, exact duplicates, and near duplicates unless `confirm_new` is set.
- **`add_note(concept_id, ...)`**: adds a note, aliases, related links and/or quiz questions to an existing concept.
- **`get_quiz(concept_id | "due", limit?)`**: returns stored quiz questions for one concept, or a batch of due questions (up to 10 by default) plus how many remain.
- **`submit_quiz_result(question_id, correct, learner_answer?)`**: records an attempt, moves the question between Leitner boxes, and updates the concept's box-based mastery score.
- **`record_recall(concept_id, grade, gaps, recall_text?)`**: logs how a free recall went. It is history only and does not change the schedule.
- A subject config in the repo: Phase 1 ships one subject, **AI Engineering**, with nine categories. The data model already allows more subjects later.
- Project config for Claude Code (`.mcp.json`), a database setup script (plus a Docker Compose file for machines without Postgres), and SQL migrations.
- The server never calls an LLM. The user's own Claude summarizes notes, drafts versions for the learner to choose from, writes quiz questions, grades answers and recall, and judges whether a topic is in scope. The server stores the data, enforces the rules and schedules reviews.

Out of scope for Phase 1: auth, multiple users, an HTTP transport, sharing, a web app, editing or deleting concepts and notes, more than one active subject, grading inside the server, and LLM calls from the server.

## Capabilities

### New Capabilities

- `concept-store`: concepts and their notes, sources, authors, verification, aliases, related links and quiz questions; the subject and category config; and the rules for `save_concept` and `add_note` (sources required, scope, duplicates, near duplicates, size limits).
- `knowledge-search`: looking up concepts by title, alias, acronym or full text; match statuses; the result shape; and `next_step` guidance for the LLM, including the scope check.
- `quiz-review`: serving quiz questions, recording quiz attempts, Leitner scheduling, the box-based mastery score, and the recall log.
- `mcp-server`: the stdio MCP server itself: the six tools, structured JSON results and errors, database configuration, and the no-LLM boundary.

### Modified Capabilities

None. The project has no specs yet.

## Impact

- **Code**: new modules under `src/pulsar_mcp/` (server, database access, subjects config, store, search, quiz, recall, guidance). The placeholder `main()` is replaced by the server entry point.
- **Dependencies** (to be confirmed before `uv add`, per CLAUDE.md): `mcp` (official MCP Python SDK, ≥2.3), `psycopg[binary]` (Postgres driver), and `python-dotenv` for loading `.env`. The subject config is TOML, read with the standard library. Pydantic comes with `mcp`.
- **Infrastructure**: local Postgres 18 (native service on port 5433) with the `pg_trgm` extension, plus a separate test database for pytest; a `docker-compose.yml` on port 5434 for other machines.
- **Config**: `DATABASE_URL` in `.env` / `.env.example`; `subjects.toml` in the repo; a project-scoped `.mcp.json` for Claude Code.
