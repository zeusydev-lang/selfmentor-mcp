"""Free recall attempts: logged as history, never part of the schedule or score."""

from collections.abc import Sequence
from datetime import datetime
from typing import get_args

import psycopg
from psycopg.types.json import Jsonb

from selfmentor_mcp import store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import Grade, RecordRecallResult
from selfmentor_mcp.subjects import Subject

GRADES = get_args(Grade)


def record(
    conn: psycopg.Connection,
    subject: Subject,
    concept_id: int,
    grade: str,
    gaps: Sequence[str],
    recall_text: str | None,
    now: datetime,
) -> RecordRecallResult:
    """Log one recall of a concept and return the learner's updated progress."""
    if grade not in GRADES:
        raise SelfMentorError(
            "invalid_input", "grade must be missed, partial or solid.", field="grade"
        )
    clean_gaps = []
    for i, gap in enumerate(gaps):
        if not gap.strip():
            raise SelfMentorError("invalid_input", "A gap is blank.", field=f"gaps.{i}")
        clean_gaps.append(gap.strip())
    text = recall_text if recall_text and recall_text.strip() else None

    with store.transaction(conn):
        found = conn.execute(
            "SELECT 1 FROM concepts WHERE id = %s AND subject = %s",
            (concept_id, subject.id),
        ).fetchone()
        if found is None:
            raise store.concept_not_found(concept_id)
        conn.execute(
            "INSERT INTO recalls (concept_id, grade, gaps, recall_text, recalled_at)"
            " VALUES (%s, %s, %s, %s, %s)",
            (concept_id, grade, Jsonb(clean_gaps), text, now),
        )
        view = store.load_concept(conn, concept_id, now)
    return RecordRecallResult(
        status="recorded", concept_id=concept_id, progress=view.progress
    )
