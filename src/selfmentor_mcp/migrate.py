"""Apply the SQL files in migrations/ in order, each one once.

  uv run python -m selfmentor_mcp.migrate         # main database (DATABASE_URL)
  uv run python -m selfmentor_mcp.migrate --test  # test database (TEST_DATABASE_URL)

Applied files are recorded in schema_migrations, so running it again does nothing.
"""

import argparse
import sys
from pathlib import Path

import psycopg

from selfmentor_mcp import db
from selfmentor_mcp.errors import SelfMentorError

MIGRATIONS_DIR = db.PROJECT_ROOT / "migrations"
# Any fixed number works; it only stops two runs from migrating at the same time.
LOCK_ID = 7_220_301


def migration_files(folder: Path = MIGRATIONS_DIR) -> list[Path]:
    """The .sql files in name order, so 001_ runs before 002_."""
    return sorted(folder.glob("*.sql"))


def migrate(url: str, folder: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations to `url` and return the names applied."""
    applied: list[str] = []
    with db.connect(url) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.commit()
        for path in migration_files(folder):
            # One transaction per file: a failed file leaves nothing half-applied.
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
                done = conn.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = %s", (path.name,)
                ).fetchone()
                if done:
                    continue
                # No parameters, so psycopg sends the whole file as one script.
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)", (path.name,)
                )
                applied.append(path.name)
    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--test",
        action="store_true",
        help=f"migrate {db.TEST_DATABASE_URL_VAR} instead",
    )
    args = parser.parse_args(argv)
    var = db.TEST_DATABASE_URL_VAR if args.test else db.DATABASE_URL_VAR
    try:
        url = db.database_url(var)
        applied = migrate(url)
    except SelfMentorError as error:
        print(f"Migration failed: {error.message}", file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"Migration failed: {error}", file=sys.stderr)
        return 1
    target = db.redact(url)
    if applied:
        print(f"Applied to {target}: {', '.join(applied)}")
    else:
        print(f"{target} is up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
