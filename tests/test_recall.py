"""Database tests for logging recall attempts."""

from pathlib import Path
from typing import Any

import psycopg
import pytest

from selfmentor_mcp import quiz, recall, store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import NoteIn, QuizQuestionIn
from selfmentor_mcp.subjects import Subject, active_subject

pytestmark = pytest.mark.db


@pytest.fixture
def subject(subjects_file: Path) -> Subject:
    return active_subject()


@pytest.fixture
def concept_id(db_conn: psycopg.Connection, subject: Subject, clock: Any) -> int:
    view = store.save_concept(
        db_conn,
        subject,
        title="Reranking",
        category="rag",
        note=NoteIn(
            text="Reorder retrieved passages.", author="learner", sources=["s"]
        ),
        quiz_questions=[QuizQuestionIn(question="Why?", answer="Precision")],
        now=clock(),
    )
    return view.concept.id


def _record(conn: Any, subject: Subject, concept_id: int, now: Any, **kw: Any) -> Any:
    args = {"grade": "partial", "gaps": [], "recall_text": None, **kw}
    return recall.record(conn, subject, concept_id, now=now, **args)


def test_recall_logged(
    db_conn: Any, subject: Subject, concept_id: int, clock: Any
) -> None:
    clock.advance(hours=2)
    result = _record(
        db_conn,
        subject,
        concept_id,
        clock(),
        gaps=["didn't mention reranking", "  cross-encoders "],
        recall_text="It sorts results again.",
    )
    assert (result.status, result.concept_id) == ("recorded", concept_id)
    progress = result.progress
    assert (progress.recall_count, progress.last_recall_grade) == (1, "partial")
    assert progress.last_recalled_at == clock()
    stored = db_conn.execute("SELECT gaps, recall_text FROM recalls").fetchone()
    assert stored == (
        ["didn't mention reranking", "cross-encoders"],
        "It sorts results again.",
    )

    clock.advance(hours=1)
    again = _record(db_conn, subject, concept_id, clock(), grade="solid")
    assert (again.progress.recall_count, again.progress.last_recall_grade) == (
        2,
        "solid",
    )


@pytest.mark.parametrize(
    ("kw", "field"),
    [({"grade": "great"}, "grade"), ({"gaps": ["ok", " "]}, "gaps.1")],
)
def test_invalid_input(
    db_conn: Any, subject: Subject, concept_id: int, clock: Any, kw: dict, field: str
) -> None:
    with pytest.raises(SelfMentorError) as caught:
        _record(db_conn, subject, concept_id, clock(), **kw)
    assert (caught.value.code, caught.value.field) == ("invalid_input", field)
    assert db_conn.execute("SELECT count(*) FROM recalls").fetchone() == (0,)


def test_unknown_concept(db_conn: Any, subject: Subject, clock: Any) -> None:
    with pytest.raises(SelfMentorError) as caught:
        _record(db_conn, subject, 999, clock())
    assert caught.value.code == "concept_not_found"


def test_solid_recall_leaves_the_schedule_alone(
    db_conn: Any, subject: Subject, concept_id: int, clock: Any
) -> None:
    def state() -> Any:
        boxes = db_conn.execute(
            "SELECT box, next_review_at FROM quiz_questions"
        ).fetchall()
        view = store.load_concept(db_conn, concept_id, clock())
        return (
            boxes,
            view.concept.score,
            view.progress.best_score,
            view.progress.due_for_review,
        )

    before = state()
    assert before[3] is True
    _record(db_conn, subject, concept_id, clock(), grade="solid")
    assert state() == before
    assert quiz.get_due(db_conn, subject, clock()).concepts[0].id == concept_id
