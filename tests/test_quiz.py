"""Tests for the Leitner schedule, mastery, fetching quizzes and recording answers."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest

from selfmentor_mcp import quiz, store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import NoteIn, QuizQuestionIn
from selfmentor_mcp.subjects import Subject, active_subject

AT = datetime(2026, 1, 1, 9, tzinfo=UTC)

# --- schedule and mastery (pure) ---------------------------------------------------


@pytest.mark.parametrize(
    ("box", "correct", "new_box", "days"),
    [
        (2, True, 3, 7),
        (5, True, 5, 30),
        (4, False, 1, 1),
        (1, True, 2, 3),
        (1, False, 1, 1),
        (3, True, 4, 14),
    ],
)
def test_schedule(box: int, correct: bool, new_box: int, days: int) -> None:
    assert quiz.schedule(box, correct, AT) == (
        new_box,
        AT + timedelta(days=days),
    )


@pytest.mark.parametrize(
    ("boxes", "score"),
    [
        ([5, 3], Decimal("0.75")),
        ([1, 1], Decimal("0.00")),
        ([5], Decimal("1.00")),
        ([1, 2], Decimal("0.13")),  # 0.125 rounds half up, as Postgres would
        ([1, 1, 2], Decimal("0.08")),
        ([], None),
    ],
)
def test_mastery(boxes: list[int], score: Decimal | None) -> None:
    assert quiz.mastery(boxes) == score


# --- database ---------------------------------------------------------------------


@pytest.fixture
def subject(subjects_file: Path) -> Subject:
    return active_subject()


def _q(i: int = 0) -> QuizQuestionIn:
    return QuizQuestionIn(question=f"Question {i}?", answer=f"Answer {i}")


@pytest.fixture
def save(db_conn: psycopg.Connection, subject: Subject, clock: Any) -> Any:
    def _save(title: str, questions: int = 0, **kw: Any) -> store.ConceptView:
        note = NoteIn(text=f"Notes on {title}.", author="learner", sources=["course"])
        return store.save_concept(
            db_conn,
            subject,
            title=title,
            category="rag",
            note=note,
            quiz_questions=[_q(i) for i in range(questions)],
            confirm_new=True,
            now=clock(),
            **kw,
        )

    return _save


def _question_ids(conn: psycopg.Connection, concept_id: int) -> list[int]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT id FROM quiz_questions WHERE concept_id = %s ORDER BY position",
            (concept_id,),
        )
    ]


@pytest.mark.db
def test_known_concept(save: Any, db_conn: Any, subject: Subject, clock: Any) -> None:
    concept = save("Reranking", questions=2).concept
    result = quiz.get_for_concept(db_conn, subject, concept.id, clock())
    assert result.mode == "concept"
    [entry] = result.concepts
    assert (entry.id, entry.title, entry.has_quiz) == (concept.id, "Reranking", True)
    assert [q.answer for q in entry.questions] == ["Answer 0", "Answer 1"]
    assert {q.note_id for q in entry.questions} == {concept.notes[0].id}
    assert all(q.due and q.box == 1 for q in entry.questions)


@pytest.mark.db
def test_concept_without_questions(
    save: Any, db_conn: Any, subject: Subject, clock: Any
) -> None:
    concept = save("Reranking").concept
    [entry] = quiz.get_for_concept(db_conn, subject, concept.id, clock()).concepts
    assert (entry.has_quiz, entry.questions) == (False, [])


@pytest.mark.db
def test_unknown_concept(db_conn: Any, subject: Subject, clock: Any) -> None:
    with pytest.raises(SelfMentorError) as caught:
        quiz.get_for_concept(db_conn, subject, 999, clock())
    assert caught.value.code == "concept_not_found"


@pytest.mark.db
def test_more_due_than_the_limit(
    save: Any, db_conn: Any, subject: Subject, clock: Any
) -> None:
    for i in range(7):
        save(f"Concept {i}", questions=2)
        clock.advance(minutes=1)
    result = quiz.get_due(db_conn, subject, clock())
    questions = [q for c in result.concepts for q in c.questions]
    assert len(questions) == 10
    assert result.remaining_due == 4
    assert [c.title for c in result.concepts] == [f"Concept {i}" for i in range(5)]
    times = [q.next_review_at for q in questions]
    assert times == sorted(times)


@pytest.mark.db
def test_nothing_due(save: Any, db_conn: Any, subject: Subject, clock: Any) -> None:
    concept = save("Reranking", questions=1).concept
    [question_id] = _question_ids(db_conn, concept.id)
    quiz.submit(db_conn, subject, question_id, True, None, clock())
    result = quiz.get_due(db_conn, subject, clock())
    assert (result.concepts, result.remaining_due) == ([], 0)
    assert result.next_due_at == clock() + timedelta(days=3)


@pytest.mark.db
def test_nothing_saved_nothing_due(db_conn: Any, subject: Subject, clock: Any) -> None:
    result = quiz.get_due(db_conn, subject, clock())
    assert (result.concepts, result.remaining_due, result.next_due_at) == ([], 0, None)


@pytest.mark.db
def test_due_straight_after_saving(
    save: Any, db_conn: Any, subject: Subject, clock: Any
) -> None:
    save("Reranking", questions=2)
    result = quiz.get_due(db_conn, subject, clock(), limit=20)
    assert [len(c.questions) for c in result.concepts] == [2]


@pytest.mark.db
def test_attempt_recorded_with_an_answer(
    save: Any, db_conn: Any, subject: Subject, clock: Any
) -> None:
    concept = save("Reranking", questions=2).concept
    first, _ = _question_ids(db_conn, concept.id)
    result = quiz.submit(db_conn, subject, first, True, "my answer", clock())
    assert (result.status, result.question_id, result.box) == ("recorded", first, 2)
    assert result.next_review_at == clock() + timedelta(days=3)
    assert (result.score, result.best_score) == (0.13, 0.13)
    assert result.progress.quiz_attempts == 1
    assert result.progress.last_attempt_at == clock()
    assert result.review_note is None
    stored = db_conn.execute(
        "SELECT correct, learner_answer FROM quiz_attempts"
    ).fetchall()
    assert stored == [(True, "my answer")]


@pytest.mark.db
def test_unknown_question_records_nothing(
    db_conn: Any, subject: Subject, clock: Any
) -> None:
    with pytest.raises(SelfMentorError) as caught:
        quiz.submit(db_conn, subject, 999, True, None, clock())
    assert (caught.value.code, caught.value.field) == (
        "question_not_found",
        "question_id",
    )
    assert db_conn.execute("SELECT count(*) FROM quiz_attempts").fetchone() == (0,)


@pytest.mark.db
def test_best_score_kept_after_a_drop(
    save: Any, db_conn: Any, subject: Subject, clock: Any
) -> None:
    concept = save("Reranking", questions=1).concept
    [question_id] = _question_ids(db_conn, concept.id)
    for _ in range(4):
        result = quiz.submit(db_conn, subject, question_id, True, None, clock())
    assert (result.box, result.score, result.best_score) == (5, 1.0, 1.0)
    result = quiz.submit(db_conn, subject, question_id, False, None, clock())
    assert (result.box, result.score, result.best_score) == (1, 0.0, 1.0)


@pytest.mark.db
def test_review_note_for_tied_and_untied_questions(
    save: Any, db_conn: Any, subject: Subject, clock: Any
) -> None:
    concept = save("Reranking", questions=1).concept
    store.add_note(db_conn, subject, concept.id, quiz_questions=[_q(9)], now=clock())
    tied, untied = _question_ids(db_conn, concept.id)
    wrong = quiz.submit(db_conn, subject, tied, False, "no idea", clock())
    note = concept.notes[0]
    assert wrong.review_note is not None
    assert (wrong.review_note.id, wrong.review_note.text) == (note.id, note.text)
    assert wrong.review_note.sources == ["course"]
    assert (
        quiz.submit(db_conn, subject, untied, False, None, clock()).review_note is None
    )
    assert quiz.submit(db_conn, subject, tied, True, None, clock()).review_note is None
