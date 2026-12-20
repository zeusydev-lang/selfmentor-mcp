# selfmentor-mcp

A mentor you build yourself: an MCP knowledge store with search, save, and spaced-review quizzes

## Commands
- Install / sync: `uv sync`
- Run tests: `uv run pytest`
- Migrate: `uv run python -m selfmentor_mcp.migrate` (test database: `--test`)
- Run the server (stdio): `uv run selfmentor-mcp`. Claude Code starts it from `.mcp.json`.
- Format: `uv run ruff format .`
- Lint: `uv run ruff check .` (auto-fix: `--fix`)
- Add a package: `uv add <package>` (dev: `uv add --dev <package>`)

## Layout
- `src/selfmentor_mcp/`: source code
- `tests/`: pure unit tests, `db` tests (TEST_DATABASE_URL, wiped per test) and `mcp.Client` tool tests (`tool_env` fixture)
- `migrations/`: SQL schema; `db/setup.sql`: one-time database setup
- `subjects.toml`: the active subject and its categories
- `evals/`: LLM and quality evals

## Conventions
- Python 3.12+, managed with uv. Never use pip directly.
- Type hints on all functions. Format and lint with ruff.
- Tests with pytest. Every MCP tool gets unit tests for its inputs and outputs.
- Specs live in openspec/. Do not change behavior without an OpenSpec change.
- MCP tools return structured JSON, never free text.
- Secrets only in .env (never committed). Provide .env.example.
- Small, focused functions. Explain non-obvious code with short comments.
- Commit messages use Conventional Commits (feat:, fix:, docs:, chore:).
- Ask before adding a new dependency.
