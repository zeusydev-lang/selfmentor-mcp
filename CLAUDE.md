# pulsar-mcp

A mentor you build yourself: an MCP knowledge store with search, save, and spaced-review quizzes

## Commands
- Install / sync: `uv sync`
- Run tests: `uv run pytest`
- Format: `uv run ruff format .`
- Lint: `uv run ruff check .` (auto-fix: `--fix`)
- Add a package: `uv add <package>` (dev: `uv add --dev <package>`)

## Layout
- `src/pulsar_mcp/`: source code
- `tests/`: unit tests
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
