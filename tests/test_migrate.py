"""Tests for the migration runner and the schema it creates."""

from pathlib import Path

import psycopg
import pytest

from selfmentor_mcp import migrate

EXPECTED_TABLES = {
    "concepts",
    "concept_names",
    "concept_initials",
    "notes",
    "note_sources",
    "concept_links",
    "quiz_questions",
    "quiz_attempts",
    "recalls",
    "schema_migrations",
}


def test_migration_files_run_in_name_order(tmp_path: Path) -> None:
    for name in ("010_later.sql", "002_second.sql", "001_first.sql", "notes.txt"):
        (tmp_path / name).write_text("", encoding="utf-8")
    names = [path.name for path in migrate.migration_files(tmp_path)]
    assert names == ["001_first.sql", "002_second.sql", "010_later.sql"]


@pytest.mark.db
def test_schema_has_every_table(db_conn: psycopg.Connection) -> None:
    rows = db_conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )
    assert {name for (name,) in rows} >= EXPECTED_TABLES


@pytest.mark.db
def test_pg_trgm_is_enabled(db_conn: psycopg.Connection) -> None:
    row = db_conn.execute(
        "SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'"
    ).fetchone()
    assert row is not None


@pytest.mark.db
def test_second_run_applies_nothing(test_database_url: str) -> None:
    # conftest already migrated the test database, so everything is applied.
    assert migrate.migrate(test_database_url) == []


@pytest.mark.db
def test_title_and_alias_are_unique_within_a_subject(
    db_conn: psycopg.Connection,
) -> None:
    concept_id = db_conn.execute(
        "INSERT INTO concepts (subject, title, category)"
        " VALUES ('ai-engineering', 'RAG', 'rag') RETURNING id"
    ).fetchone()[0]
    insert_name = (
        "INSERT INTO concept_names (concept_id, subject, name, name_norm, is_title)"
        " VALUES (%s, %s, %s, %s, %s)"
    )
    db_conn.execute(insert_name, (concept_id, "ai-engineering", "RAG", "rag", True))
    # The same normalized name in another subject is fine.
    db_conn.execute(insert_name, (concept_id, "physics", "Rag", "rag", False))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db_conn.execute(
            insert_name, (concept_id, "ai-engineering", "rag", "rag", False)
        )
    db_conn.rollback()


@pytest.mark.db
def test_notes_are_searchable_by_full_text(db_conn: psycopg.Connection) -> None:
    concept_id = db_conn.execute(
        "INSERT INTO concepts (subject, title, category)"
        " VALUES ('ai-engineering', 'Reranking', 'rag') RETURNING id"
    ).fetchone()[0]
    db_conn.execute(
        "INSERT INTO notes (concept_id, author, text) VALUES (%s, 'learner', %s)",
        (concept_id, "A cross-encoder rescores the top retrieved chunks."),
    )
    row = db_conn.execute(
        "SELECT concept_id FROM notes"
        " WHERE search_doc @@ websearch_to_tsquery('english', 'rescoring chunks')"
    ).fetchone()
    assert row == (concept_id,)


@pytest.mark.db
def test_connections_use_utc(db_conn: psycopg.Connection) -> None:
    row = db_conn.execute("SHOW TIME ZONE").fetchone()
    assert row is not None and row[0] == "UTC"
