"""Shared test setup.

Tests marked `db` run only against the test database in TEST_DATABASE_URL, which
is migrated once per run and wiped before every db test.

Safety:
  - TEST_DATABASE_URL missing, or the database unreachable: db tests are skipped.
  - TEST_DATABASE_URL pointing at the same database as DATABASE_URL: the whole run
    stops before anything is touched.
"""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from selfmentor_mcp import db, migrate
from selfmentor_mcp.errors import SelfMentorError

FIXED_NOW = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

TEST_SUBJECTS_TOML = """\
[[subjects]]
id = "ai-engineering"
name = "AI Engineering"
description = "How to build, evaluate and run systems on top of large language models."
categories = [
  "llm-fundamentals", "prompting", "rag", "embeddings", "agents",
  "evals", "safety", "mlops", "data",
]
"""


class Clock:
    """A fixed, movable 'now' to pass wherever code takes a `now` callable."""

    def __init__(self, start: datetime = FIXED_NOW) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> datetime:
        """Move time forward, e.g. clock.advance(days=3)."""
        self.current += timedelta(**delta)
        return self.current


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def subjects_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A known subjects config, used instead of the repo's subjects.toml."""
    path = tmp_path / "subjects.toml"
    path.write_text(TEST_SUBJECTS_TOML, encoding="utf-8")
    monkeypatch.setenv("SELFMENTOR_SUBJECTS_FILE", str(path))
    return path


def pytest_configure(config: pytest.Config) -> None:
    """Stop the run before any test if the test database is the main database."""
    test_url = os.environ.get(db.TEST_DATABASE_URL_VAR, "").strip()
    main_url = os.environ.get(db.DATABASE_URL_VAR, "").strip()
    if test_url and main_url and db.same_database(test_url, main_url):
        pytest.exit(
            f"{db.TEST_DATABASE_URL_VAR} points at the same database as "
            f"{db.DATABASE_URL_VAR}. Tests wipe it, so the run was stopped.",
            returncode=2,
        )


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """The migrated test database, or a skip if there isn't a reachable one."""
    try:
        url = db.database_url(db.TEST_DATABASE_URL_VAR)
        migrate.migrate(url)
    except SelfMentorError as error:
        pytest.skip(f"No test database: {error.message}")
    return url


def _wipe(conn: psycopg.Connection) -> None:
    tables = conn.execute(
        "SELECT tablename FROM pg_tables"
        " WHERE schemaname = 'public' AND tablename <> 'schema_migrations'"
    ).fetchall()
    if tables:
        names = ", ".join(f'"{name}"' for (name,) in tables)
        conn.execute(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
    conn.commit()


@pytest.fixture
def db_conn(test_database_url: str) -> Iterator[psycopg.Connection]:
    """A connection to the freshly wiped test database."""
    with db.connect(test_database_url) as conn:
        _wipe(conn)
        yield conn


@pytest.fixture(autouse=True)
def _db_marker_guard(request: pytest.FixtureRequest) -> None:
    """Tests marked `db` get a wiped database, or are skipped without one."""
    if request.node.get_closest_marker("db"):
        request.getfixturevalue("db_conn")


@pytest.fixture
def tool_env(
    test_database_url: str,
    subjects_file: Path,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> Clock:
    """Point the server's tools at the wiped test database and the fixed clock.

    Use it with the `db` marker. DATABASE_URL is replaced for the test only, so a
    tool call can never reach the real database.
    """
    from selfmentor_mcp import server

    monkeypatch.setenv(db.DATABASE_URL_VAR, test_database_url)
    monkeypatch.setattr(server, "clock", clock)
    return clock
