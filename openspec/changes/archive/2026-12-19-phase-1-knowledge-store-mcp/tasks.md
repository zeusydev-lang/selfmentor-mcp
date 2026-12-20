# Tasks

## 1. Setup and infrastructure

- [x] 1.1 Confirm the new dependencies with the user (`mcp>=2.3`, `psycopg[binary]`, `python-dotenv`; dev: `anyio` if not pulled in), then `uv add` them; verify `uv sync` succeeds and `uv run python -c "import mcp, psycopg, dotenv"` runs
- [x] 1.2 Add `db/setup.sql` (creates the `pulsar` role and the `pulsar` and `pulsar_test` databases, enables `pg_trgm` in both) for the native Postgres 18 service on 5433, plus `docker-compose.yml` (postgres:17 on 5434, named volume) with `docker/init.sql` as the alternative; verify that after the user runs `db/setup.sql`, `psql` can connect to both databases as `pulsar` and `pg_trgm` is enabled
- [x] 1.3 Add `DATABASE_URL` and `TEST_DATABASE_URL` to `.env.example` (local placeholders, no real secrets); verify `.env` is still git-ignored
- [x] 1.4 Write `migrations/001_init.sql` (concepts, concept_names, concept_initials, notes, note_sources, concept_links, quiz_questions, quiz_attempts, recalls, with constraints and indexes per design) and `src/pulsar_mcp/migrate.py`; verify `uv run python -m pulsar_mcp.migrate` applies it once and does nothing on a second run
- [x] 1.5 Add `db.py` (load `.env`, connect, map connection failures to `storage_unavailable` with the password removed) and `errors.py` (`PulsarError`); add unit tests for password redaction and the missing-URL error and verify they pass
- [x] 1.6 Add `tests/conftest.py`: migrate the test database once, truncate tables before each test, refuse to run if `TEST_DATABASE_URL == DATABASE_URL`, skip `db` tests if Postgres can't be reached, and provide fixed clock and subjects-file fixtures; register the `db` marker; verify `uv run pytest` passes both with the database reachable and with `TEST_DATABASE_URL` pointing at a closed port (db tests skipped)

## 2. Foundations: server, names, subjects

- [x] 2.1 Create `server.py` with `MCPServer("pulsar")`, the error wrapper (`PulsarError` → an error result whose text is the error JSON), and `main()` running stdio; point the `pulsar-mcp` script at `pulsar_mcp.server:main` and remove the placeholder `main()`; verify `uv run pulsar-mcp` starts and waits on stdin
- [x] 2.2 Add `names.py` with `normalize()` and `initials()` (all words, and with small words skipped; hyphens split words; only for names of two or more words); add unit tests for case and whitespace, "Retrieval-Augmented Generation" → `rag`, "Mixture of Experts" → `moe` and `me`, and that single words give none; verify they pass
- [x] 2.3 Add `subjects.toml` (the `ai-engineering` subject with its nine categories) and `subjects.py` (load with `tomllib`, validate, expose the active subject, `PULSAR_SUBJECTS_FILE` override); add unit tests for the shipped config, an added category, and a malformed file; verify they pass
- [x] 2.4 Add `models.py` with the input models, including size limits as `Field` constraints, and the output models (`Concept`, `Note`, `Progress`, `Related`, `Candidate`, `NextStep`, `SubjectInfo`); add unit tests that over-limit input fails with the field path; verify they pass

## 3. concept-store: save_concept and add_note

- [x] 3.1 Implement `validate_write()`: blank fields, `missing_sources` on any note with text, author values, choices containing the answer, and add_note's "at least one of text/aliases/related/quiz_questions"; add pure unit tests for each concept-store validation scenario and verify they pass
- [x] 3.2 Implement `load_concept()` (notes oldest first with sources, combined sources without duplicates, computed `verified` and `has_quiz`, progress including recall fields, related links first then category fill up to 5); add db tests for combined sources, per-note verified, and explicit links before category fill; verify they pass
- [x] 3.3 Implement `store.save_concept()` in one transaction: subject category check (`out_of_scope`), exact clash (`duplicate_concept` with an add_note hint), related resolution, inserts of the concept, names, initials, first note, sources, links and questions tied to the note (box 1, due now); add db tests for a valid save, the Claude author, a category outside the subject, a duplicate title, an unknown related title, links working both ways, and rollback on a failed question insert; verify they pass
- [x] 3.4 Implement `store.add_note()`: optional note, aliases (with clash check and rebuilt initials), links, and questions (tied to the new note or `note_id` null); set score and best_score from null to 0 when the first questions arrive; add db tests for alias only, a second note appended, questions tied to the note, an unknown concept, too-long text, and an alias clash; verify they pass
- [x] 3.5 Register the `save_concept` and `add_note` tools with descriptive parameter docs (say: offer learner and Claude versions, include acronym and expanded aliases, offer quiz questions); add `mcp.Client` tests for structured `saved` / `updated` results and for `missing_sources`, `out_of_scope`, `duplicate_concept` and `invalid_input` error JSON; verify they pass

## 4. knowledge-search: search_knowledge and the near-duplicate guard

- [x] 4.1 Implement `search.candidates(conn, subject, text)`: approximate names, initials and full text over the title and notes, grouped per concept, ranked, top 5; add db tests for "embedings", "RAG" against an expanded title, "vector" giving two, and "cross-encoder" found in a note; tune the thresholds until they pass
- [x] 4.2 Implement `search.find()`: normalized exact match → found, otherwise candidates → close / several / not_found, and attach the concept via `load_concept` for found and close; add db tests for match by title, by alias, a normalized query, and not_found; verify they pass
- [x] 4.3 Implement `guidance.next_step()` with the recall_first, show (alias offer for close) and save_new (scope check first, recall as it stands or fill gaps, both versions, source required) templates; add unit tests for each action and its key phrases; verify they pass
- [x] 4.4 Wire the near-duplicate guard into `save_concept` (same `candidates()` on the title and aliases, `possible_duplicate` with candidates in `details`, skipped with `confirm_new`); add db tests for "RAG" against "Retrieval-Augmented Generation" and for a confirmed retry; verify they pass
- [x] 4.5 Register the `search_knowledge` tool; add `mcp.Client` tests that a saved concept searched by title returns `found` with `next_step.action == "recall_first"` and all notes, that `subject` is present, that a concept without a quiz shows null scores, and that a blank query errors; verify they pass

## 5. quiz-review: get_quiz, submit_quiz_result, record_recall

- [x] 5.1 Implement the pure functions `quiz.schedule()` and `quiz.mastery()`; add unit tests for box 2 correct → 3 (+7d), box 5 correct → 5 (+30d), box 4 wrong → 1 (+1d), boxes [5, 3] → 0.75, new questions → 0, and no questions → None; verify they pass
- [x] 5.2 Implement `quiz.get_for_concept()` and `quiz.get_due(now, limit)` (grouped by concept, earliest due first, `remaining_due`, `next_due_at`); add db tests for a known concept, a concept without questions, an unknown id, 14 due with a limit of 10, nothing due, and questions due straight after saving; verify they pass
- [x] 5.3 Implement `quiz.submit(question_id, correct, learner_answer, now)`: insert the attempt, reschedule, recompute score and best_score in one transaction, and return `review_note` on a wrong answer; add db tests for an attempt recorded with an answer, an unknown question recording nothing, best_score kept after a drop, and review_note for tied and untied questions; verify they pass
- [x] 5.4 Implement `recall.record(concept_id, grade, gaps, recall_text, now)`; add db tests for a recall logged (count, grade, time), an invalid grade, an unknown concept, and that a solid recall leaves boxes, due state and score unchanged; verify they pass
- [x] 5.5 Register the `get_quiz` (`target`: concept id or "due", `limit`), `submit_quiz_result` and `record_recall` tools, with descriptions telling Claude to ask before revealing answers and to use `review_note`; add `mcp.Client` tests for structured output and the `invalid_input`, `concept_not_found` and `question_not_found` errors; verify they pass

## 6. Claude Code integration and docs

- [x] 6.1 Add a project-scoped `.mcp.json` launching `uv run pulsar-mcp`; add an `mcp.Client` test that lists exactly the six tools, each with an output schema; verify it passes
- [x] 6.2 Update README (database setup with `db/setup.sql` or Docker, migrations, `.env`, `subjects.toml`, running the tests, connecting from Claude Code, the recall → search → quiz flow) and the CLAUDE.md commands; verify the README steps work on fresh `pulsar` and `pulsar_test` databases
- [x] 6.3 End-to-end check from Claude Code: `/mcp` shows pulsar connected; recall a topic, see `not_found` → save_new, save it with a source and quiz; search it again (found + recall_first, record_recall logged); add a note and an alias; get the due quiz, answer one wrongly (review_note) and one correctly; ask about an out-of-scope topic and see that nothing is saved; record the outcome in the PR description (checked 2026-12-19/20 in Claude Code and Desktop; the add-note and wrong-answer steps are covered by the mcp.Client tests at the user's call; results on #7)
- [x] 6.4 Run `uv run ruff format .`, `uv run ruff check .` and `uv run pytest`; verify all are clean and no LLM SDK appears in `uv tree`

## Workflow follow-up

- Archive the change after the PR is reviewed and merged.
