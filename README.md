# selfmentor-mcp

A mentor you build yourself: an MCP knowledge store with search, save, and spaced-review quizzes.

selfmentor is a local MCP server that keeps a personal library of AI engineering concepts in your own words. Your own Claude (for example, Claude Code) talks to it over stdio. The server stores your notes, finds them again, and schedules quiz reviews. It never calls an LLM itself: Claude does the summarizing, the note drafts, the quiz questions and the grading, working from your saved notes.

## Status

Phase 1: one learner on one machine, one subject (`ai-engineering`), six tools. No auth, no HTTP and no web app yet.

## What you need

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Postgres 15 or newer with the `pg_trgm` extension (included with standard Postgres builds). You can use a native install or Docker.
- [Claude Code](https://claude.com/claude-code), to use the tools

## Setup

### 1. Install

```bash
uv sync
```

### 2. Create the databases

You need two databases: `pulsar` for your library, and `pulsar_test`, which the tests wipe before every test. (The database and role keep the project's earlier name, pulsar.)

**Native Postgres** (this repo assumes Postgres 18 on port 5433). Run this once as the `postgres` superuser, choosing a password for the `pulsar` role:

```bash
psql -h localhost -p 5433 -U postgres -v pulsar_password='choose-a-password' -f db/setup.sql
```

It creates the `pulsar` login role, both databases, and `pg_trgm` in each. Running it again is safe: it skips anything that already exists.

**Docker**, as an alternative. It uses host port 5434, so it won't clash with a native server:

```bash
PULSAR_DB_PASSWORD=choose-a-password docker compose up -d
```

### 3. Configure `.env`

```bash
cp .env.example .env
```

Put the password you chose into both URLs (use port 5434 for Docker):

```
DATABASE_URL=postgresql://pulsar:choose-a-password@localhost:5433/pulsar
TEST_DATABASE_URL=postgresql://pulsar:choose-a-password@localhost:5433/pulsar_test
```

`.env` is gitignored. The server loads it from the repo root wherever it is started from, and real environment variables override it. The two URLs must point at different databases: if they don't, the test run stops before it touches anything.

### 4. Run the migrations

```bash
uv run python -m selfmentor_mcp.migrate          # the pulsar database
uv run python -m selfmentor_mcp.migrate --test   # the pulsar_test database (pytest also does this)
```

Each run applies only the files in `migrations/` that haven't been applied yet, and prints "up to date" when there is nothing to do.

### 5. Run the tests

```bash
uv run pytest
```

Tests marked `db` use `TEST_DATABASE_URL`. They are skipped, not failed, when that database can't be reached, so a run without Postgres still checks the pure code.

## Connect from Claude Code

The repo ships a project-scoped [`.mcp.json`](.mcp.json) that starts the server with `uv run selfmentor-mcp`:

1. Open Claude Code in this folder (`claude` from the repo root).
2. Approve the `selfmentor` server when Claude Code asks about the project's MCP servers.
3. Run `/mcp`: it should show `selfmentor` as connected, with six tools.

To use the library from other folders, add it at user scope instead:

```bash
claude mcp add --scope user selfmentor -- uv run --directory /path/to/selfmentor-mcp selfmentor-mcp
```

## The learning loop

Six tools, each returning JSON. An error is a JSON object with a `code`, such as `missing_sources` or `out_of_scope`.

| Tool | What it does |
|---|---|
| `search_knowledge` | Looks a topic up: `found`, `close`, `several` or `not_found`, with a `next_step` for Claude |
| `save_concept` | Saves a new concept with its first note (at least one source), aliases, links and optional quiz questions |
| `add_note` | Adds a note, aliases, links or questions to a saved concept |
| `get_quiz` | Returns a concept's questions, or the ones due for review (`"due"`) |
| `submit_quiz_result` | Records an answer and reschedules the question (Leitner boxes: 1, 3, 7, 14, 30 days) |
| `record_recall` | Logs how a free recall went (`missed`, `partial`, `solid`) and its gaps |

A typical session:

1. **Recall first.** Ask Claude about a topic ("what do I know about RAG?"). Claude asks you to explain it in your own words before showing anything.
2. **Search.** Claude calls `search_knowledge`.
   - `found`: Claude summarizes your saved notes (not its own knowledge), compares them with your recall, points out the gaps, and logs it with `record_recall`.
   - `close` or `several`: Claude asks which concept you meant, and offers to save your wording as an alias.
   - `not_found`: Claude first checks the topic fits the subject. If it does, Claude offers your version and its own sourced version of a note, and saves the one you pick with `save_concept`.
3. **Quiz.** Ask for your due questions. Claude calls `get_quiz("due")`, asks one question at a time, grades your answer, and calls `submit_quiz_result`. After a wrong answer, it shows the note to reread.

New questions are due straight away. A right answer moves a question up a box and reviews it later; a wrong one sends it back to box 1, due tomorrow.

## Subjects and categories

[`subjects.toml`](subjects.toml) lists the subject and its categories (`llm-fundamentals`, `prompting`, `rag`, `embeddings`, `agents`, `evals`, `safety`, `mlops`, `data`). To add a category, add it to the list and restart the server: no migration is needed. Set `SELFMENTOR_SUBJECTS_FILE` to use another file.

## Layout

- `src/selfmentor_mcp/`: the server (`server.py`) and its modules (`store`, `search`, `guidance`, `quiz`, `recall`, `models`, `names`, `subjects`, `db`, `migrate`, `errors`)
- `migrations/`: the SQL schema, applied in order
- `db/setup.sql`, `docker-compose.yml`: database setup
- `tests/`: pytest suite (pure unit tests, `db` tests, and `mcp.Client` tool tests)
- `openspec/`: specs and changes; behaviour changes start here

## License

[MIT](LICENSE)
