# Design

## Context

The repo is a fresh uv scaffold: `src/pulsar_mcp/__init__.py` has a placeholder `main()`, there is one smoke test, and there are no dependencies yet. CLAUDE.md requires typed functions, ruff, pytest unit tests for every MCP tool, structured JSON results, secrets only in `.env`, and asking before adding a dependency. The sibling project `echo-check-mcp` already uses the official SDK (`mcp` 2.3, `MCPServer`, `ToolError`, in-memory `mcp.Client` in tests); this design follows the same patterns. See proposal.md for the motivation, and the four specs for the required behaviour.

## Goals / Non-Goals

**Goals:**
- Thin tool layer: each of the six tools validates input, calls one domain function, and returns a Pydantic model as structured output.
- Domain logic that can be tested without MCP. Normalization, acronym derivation, Leitner scheduling, mastery and `next_step` text are pure functions.
- A schema that enforces the key rules itself (unique names per subject, sources on notes, box range) as well as checking them in code.

**Non-Goals:**
- Editing or deleting concepts, notes, aliases or links; more than one active subject; embeddings or vector search.
- Connection pooling or async database access. Tools are sync functions, which `MCPServer` runs in a worker thread.
- Paging notes in search results.

## Decisions

### Module layout
- `server.py`: the `MCPServer("pulsar")` instance, the six tools, the error wrapper, and `main()` (stdio).
- `models.py`: Pydantic input and output models (`NoteIn`, `QuizQuestionIn`, `Concept`, `Note`, `Progress`, `Related`, `Candidate`, `NextStep`, `SubjectInfo`, results per tool). These give each tool its output schema.
- `errors.py`: `PulsarError(code, message, field=None, details=None)`, plus `invalid_input()` that turns a pydantic `ValidationError` into one error naming every failing field path. `server.py` returns errors as a `CallToolResult(is_error=True)` whose only text is the error's JSON: a `@tool_errors` wrapper does this for errors raised in a tool, and a `PulsarServer(MCPServer)` subclass overrides `call_tool` for arguments the SDK rejects before the tool runs. (Raising `ToolError` isn't enough: the SDK prefixes its text with "Error executing tool …", so it wouldn't be a JSON object.)
- `subjects.py`: loads and validates `subjects.toml` (read with the standard library's `tomllib`) (a list of subjects, each with id, name, description and categories) and exposes the active subject. Phase 1 picks the only entry.
- `names.py`: `normalize()` and `initials()`, which give the full and small-word-skipping acronym forms.
- `db.py`: reads `DATABASE_URL` (through python-dotenv) and opens a psycopg connection for each tool call, with the session's time zone set to UTC so times come back in UTC whatever the server's own setting. A connection failure becomes `storage_unavailable`, with the password removed.
- `store.py` (save_concept, add_note, validation, duplicate guard, concept assembly), `search.py`, `quiz.py` (get, submit, plus the pure `schedule()` and `mastery()`), `recall.py`, `guidance.py` (the `next_step` text).
- `migrate.py`: applies `migrations/*.sql` in order and records each in `schema_migrations`. Run it with `uv run python -m pulsar_mcp.migrate`.

Alternative: one `server.py`, rejected because it would mix SQL, scheduling and MCP code and make the pure logic hard to unit test.

### Subject config in TOML, not in the database
`subjects.toml` sits at the repo root, and its path can be overridden with `PULSAR_SUBJECTS_FILE`. The database stores only `concepts.subject` (text) and `concepts.category` (text), with no foreign key to a subjects table. So adding a category or subject means editing the config, with no migration (concept-store "Category added in config"). The server checks categories against the config when writing. If someone removes a category from the config, existing concepts keep it and stay readable.

Alternative: a subjects table, rejected because it would need migrations and seed data for something that is configuration. TOML is read with the standard library's `tomllib`, so no new dependency is needed.

### Schema (migrations/001_init.sql)
- `concepts(id bigint identity, subject text, title, category, score numeric(3,2) NULL, best_score numeric(3,2) NULL, created_at, updated_at)`. `verified` and `has_quiz` are computed when a concept is read, not stored.
- `concept_names(concept_id, subject, name, name_norm, is_title bool, UNIQUE(subject, name_norm))`: one row per title and per alias. A single index enforces "unique within a subject".
- `concept_initials(concept_id, initials)`: the derived acronym forms, rebuilt whenever names are added, and indexed for equality lookup.
- `notes(id bigint identity, concept_id, author text CHECK IN ('learner','claude'), text, verified bool default false, created_at, search_doc tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED)`
- `note_sources(note_id, position, text CHECK (btrim(text) <> ''))`
- `concept_links(a_id, b_id, CHECK (a_id < b_id), PRIMARY KEY (a_id, b_id))`: one row per pair, and that ordering makes links work in both directions.
- `quiz_questions(id, concept_id, note_id NULL, position, question, answer, choices jsonb NULL, box smallint default 1 CHECK 1..5, next_review_at timestamptz, created_at)`
- `quiz_attempts(id, question_id, correct bool, learner_answer text NULL, attempted_at)`
- `recalls(id, concept_id, grade text CHECK IN ('missed','partial','solid'), gaps jsonb, recall_text NULL, recalled_at)`
- Indexes: GIN trigram on `concept_names.name_norm`, GIN on `notes.search_doc`, a btree on `quiz_questions.next_review_at`, and foreign-key indexes.
- IDs are integers, which are easier for an LLM to quote back than UUIDs. Timestamps are `timestamptz`, in UTC.

`score` and `best_score` are stored, not computed when read, because `best_score` needs history. Both are null until a concept has questions. `submit_quiz_result` and `add_note` (when it adds the first questions) update them in the same transaction.

### Search
1. Exact: `concept_names.name_norm = normalize(query)` within the subject gives `found`.
2. Otherwise, candidates are drawn from three sources, then grouped per concept and ranked by their best signal, keeping the top 5:
   - approximate names: `similarity(name_norm, q) >= 0.3` or `word_similarity(q, name_norm) >= 0.6`
   - initials: `concept_initials.initials = compact(q)`, where `compact` lower-cases and removes spaces, dots and hyphens, given a fixed high rank
   - full text: `notes.search_doc @@ websearch_to_tsquery('english', q)`, or the title matched the same way, ranked with `ts_rank`
3. Map the result: one candidate gives `close`, two or more give `several`, none gives `not_found`.

The near-duplicate guard in `save_concept` calls the same candidate function for the new title and each alias, so search and save can't drift apart. The thresholds are module constants and will be tuned against the spec scenarios ("embedings", "RAG", "vector").

### Concept assembly
One function, `load_concept(conn, id, now)`, builds the `Concept`, `Progress` and `related` used by search, by both write tools and by `submit_quiz_result`, so every tool returns the same shape:
- notes in id order, each with its sources; `sources` is the combined list with duplicates removed, in first-seen order. Two sources count as the same when they match after `normalize()` (trimmed, single-spaced, case-folded), so "Lewis 2020" and "lewis 2020" appear once, spelled as first seen. Each note still keeps its own sources exactly as saved.
- `verified` = every note verified; `has_quiz` = at least one question
- related = explicit links (both directions), then same-category concepts ordered by `updated_at desc`, up to 5 in total

### Leitner scheduling, mastery, recall
- `INTERVALS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30}` days. `schedule(box, correct, at) -> (new_box, next_review_at)` is pure.
- `mastery(boxes) -> Decimal | None` = `round(mean((b - 1) / 4), 2)`, or None when there are no questions. `best_score = max(best_score, score)`. It rounds half up (0.125 gives 0.13, as Postgres `round` does), and every write that changes boxes stores its result through `store.refresh_score`, so there is one scoring rule.
- `get_quiz` always sets `next_due_at` to the earliest review after now (for "due", across the subject; for a concept, within it), or null when there is none. When nothing is due, that is the next review the spec asks for.
- Scheduling is per question. A concept is due when any of its questions is due.
- `record_recall` only inserts into `recalls`. Progress reads `count`, `max(recalled_at)` and the latest grade from that table.
- Time comes from an injectable clock (`now: Callable[[], datetime]`, UTC), so tests can fix it. "Due" queries take `now` as a parameter.

### Validation order for writes
Pydantic checks shape, types and size limits (`Field(max_length=...)`, list lengths) and maps them to `invalid_input` with the field path. `validate_write()` then checks the domain rules: blank fields, `missing_sources`, author, choices containing the answer, and "at least one thing to add". After that, in one transaction:
1. category in subject (`out_of_scope`)
2. exact name clash (`duplicate_concept`, with an `add_note` hint)
3. near-duplicate guard (`possible_duplicate`, skipped when `confirm_new`)
4. related links resolved (`invalid_input`)
5. the inserts

The unique index is the backstop if two saves race.

### next_step text
`guidance.py` maps status to `(action, instructions)` using fixed templates that are filled in with the title, id and subject name. They cover recall_first, show (with the alias offer for `close`) and save_new (scope check, then save the recall as it stands or fill gaps first, then show both versions, include acronym and expanded aliases, at least one source, offer quiz questions). The tool descriptions for `get_quiz` and `submit_quiz_result` tell Claude to ask before revealing answers, and to use `review_note` after a wrong answer. Tests assert on the action and on key phrases.

### Testing
- Pure unit tests cover `normalize`, `initials`, `schedule`, `mastery`, `validate_write`, subject config loading, and `guidance`.
- Tool tests use the in-memory `mcp.Client(server)` (as echo-check does), with async tests run through anyio, against a real Postgres test database.
- The test database is `pulsar_test` in the same container, set by `TEST_DATABASE_URL`. `conftest.py` runs migrations once, truncates tables before each test, refuses to run if `TEST_DATABASE_URL` equals `DATABASE_URL`, and skips the `db`-marked tests if Postgres can't be reached. Tests use a fixed subjects file and a fixed clock.

Alternative: mocking psycopg, rejected because search behaviour lives in SQL (trigram, full text) and needs a real Postgres to test.

### Local infrastructure
- **This machine uses the native Postgres 18 service on port 5433** (Docker isn't installed, and native Postgres 17 already holds 5432). `db/setup.sql`, run once as the `postgres` superuser, creates a `pulsar` login role and the `pulsar` and `pulsar_test` databases owned by it, and enables `pg_trgm` in both. The migration also runs `CREATE EXTENSION IF NOT EXISTS pg_trgm`.
- `docker-compose.yml` is kept for machines without native Postgres: `postgres:17` on host port **5434** (so it can't clash with either native service), a named volume, and `docker/init.sql` doing the same setup. Phase 2 may move to Neon; the code only reads `DATABASE_URL`, so that is a URL change plus a migration run.
- `.mcp.json` (project-scoped, committed, no secrets): `{"mcpServers": {"pulsar": {"command": "uv", "args": ["run", "pulsar-mcp"]}}}`. The `pulsar-mcp` script points to `pulsar_mcp.server:main`.

## Risks / Trade-offs

- [Returning all notes floods Claude's context once a concept has many] → the 8,000-character note limit; add paging in a later phase if it actually happens.
- [Trigram and initials thresholds give odd close/several results on short queries] → constants plus targeted tests; tune against real use.
- [Derived initials collide (`ppo`)] → initials only produce `close` or `possible_duplicate`, never `found`, so a collision costs one confirmation.
- [`get_quiz` returns answers, so Claude could reveal them early] → tool descriptions say ask first. Real enforcement would need server-side grading, which is out of scope.
- [Notes can't be edited in Phase 1, so a wrong note stays] → `add_note` with a correction. Editing comes in a later phase, and `note_id` on questions already shows which questions would be affected.
- [Removing a category from the config leaves concepts with an unknown category] → they stay readable; a later phase can add a check.
- [Creating the role and databases needs the `postgres` superuser password, which only the user has] → `db/setup.sql` is run once by the user with `psql`; db tests skip cleanly until it has been run.

## Migration Plan

This is a new install with nothing to migrate. Rollback means dropping the `pulsar` and `pulsar_test` databases and the `pulsar` role (or `docker compose down -v`), and removing `.mcp.json`.
