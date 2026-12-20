"""Quiz review: fetching questions, recording answers, and the Leitner schedule.

Boxes 1-5 have intervals of 1, 3, 7, 14 and 30 days. A correct answer moves a
question up a box (staying at 5); a wrong one sends it back to box 1. A
concept's score is the mean of (box - 1) / 4 over its questions.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import psycopg
from psycopg.rows import dict_row

from selfmentor_mcp import store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import (
    QUIZ_LIMIT_DEFAULT,
    GetQuizResult,
    QuizConcept,
    QuizQuestion,
    ReviewNote,
    SubmitQuizResult,
)
from selfmentor_mcp.subjects import Subject

INTERVALS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30}  # days
TOP_BOX = max(INTERVALS)
_CENTS = Decimal("0.01")


# --- Pure scheduling and scoring -------------------------------------------------


def schedule(box: int, correct: bool, at: datetime) -> tuple[int, datetime]:
    """The question's new box and next review time after an answer at `at`."""
    new_box = min(box + 1, TOP_BOX) if correct else 1
    return new_box, at + timedelta(days=INTERVALS[new_box])


def mastery(boxes: Iterable[int]) -> Decimal | None:
    """Mean of (box - 1) / 4, rounded half up to 2 places; None with no questions."""
    boxes = list(boxes)
    if not boxes:
        return None
    mean = Decimal(sum(b - 1 for b in boxes)) / (4 * len(boxes))
    return mean.quantize(_CENTS, rounding=ROUND_HALF_UP)


# --- Reading questions ----------------------------------------------------------


_QUESTION_COLUMNS = """
    q.id, q.concept_id, c.title, q.note_id, q.question, q.choices, q.answer, q.box,
    q.next_review_at, q.next_review_at <= %(now)s AS due
"""


def _question(row: dict) -> QuizQuestion:
    return QuizQuestion(
        id=row["id"],
        note_id=row["note_id"],
        question=row["question"],
        choices=row["choices"],
        answer=row["answer"],
        box=row["box"],
        next_review_at=row["next_review_at"],
        due=row["due"],
    )


def _next_due_at(
    conn: psycopg.Connection, subject_id: str, now: datetime, concept_id: int | None
) -> datetime | None:
    """The earliest review after `now`, in the subject or in one concept."""
    row = conn.execute(
        """
        SELECT min(q.next_review_at)
        FROM quiz_questions q JOIN concepts c ON c.id = q.concept_id
        WHERE c.subject = %s AND q.next_review_at > %s
          AND (%s::bigint IS NULL OR q.concept_id = %s)
        """,
        (subject_id, now, concept_id, concept_id),
    ).fetchone()
    return None if row is None else row[0]


def get_for_concept(
    conn: psycopg.Connection, subject: Subject, concept_id: int, now: datetime
) -> GetQuizResult:
    """Every question of one concept, in the order they were added."""
    cur = conn.cursor(row_factory=dict_row)
    concept = cur.execute(
        "SELECT id, title FROM concepts WHERE id = %s AND subject = %s",
        (concept_id, subject.id),
    ).fetchone()
    if concept is None:
        raise store.concept_not_found(concept_id)
    questions = [
        _question(row)
        for row in cur.execute(
            f"SELECT {_QUESTION_COLUMNS} FROM quiz_questions q"
            " JOIN concepts c ON c.id = q.concept_id"
            " WHERE q.concept_id = %(id)s ORDER BY q.position, q.id",
            {"now": now, "id": concept_id},
        )
    ]
    return GetQuizResult(
        mode="concept",
        concepts=[
            QuizConcept(
                id=concept["id"],
                title=concept["title"],
                has_quiz=bool(questions),
                questions=questions,
            )
        ],
        remaining_due=0,
        next_due_at=_next_due_at(conn, subject.id, now, concept_id),
    )


def get_due(
    conn: psycopg.Connection,
    subject: Subject,
    now: datetime,
    limit: int = QUIZ_LIMIT_DEFAULT,
) -> GetQuizResult:
    """Up to `limit` due questions, earliest due first, grouped by concept."""
    cur = conn.cursor(row_factory=dict_row)
    rows = cur.execute(
        f"SELECT {_QUESTION_COLUMNS}, count(*) OVER () AS total_due"
        " FROM quiz_questions q JOIN concepts c ON c.id = q.concept_id"
        " WHERE c.subject = %(subject)s AND q.next_review_at <= %(now)s"
        " ORDER BY q.next_review_at, q.id LIMIT %(limit)s",
        {"now": now, "subject": subject.id, "limit": limit},
    ).fetchall()
    grouped: dict[int, QuizConcept] = {}
    for row in rows:
        group = grouped.setdefault(
            row["concept_id"],
            QuizConcept(
                id=row["concept_id"], title=row["title"], has_quiz=True, questions=[]
            ),
        )
        group.questions.append(_question(row))
    total_due = rows[0]["total_due"] if rows else 0
    return GetQuizResult(
        mode="due",
        concepts=list(grouped.values()),
        remaining_due=total_due - len(rows),
        next_due_at=_next_due_at(conn, subject.id, now, None),
    )


# --- Recording an answer --------------------------------------------------------


def question_not_found(question_id: int) -> SelfMentorError:
    return SelfMentorError(
        "question_not_found",
        f"No quiz question has id {question_id}. Use get_quiz to list them.",
        field="question_id",
    )


def submit(
    conn: psycopg.Connection,
    subject: Subject,
    question_id: int,
    correct: bool,
    learner_answer: str | None,
    now: datetime,
) -> SubmitQuizResult:
    """Record an attempt, reschedule the question and update the concept's score."""
    answer = learner_answer if learner_answer and learner_answer.strip() else None
    with store.transaction(conn):
        cur = conn.cursor(row_factory=dict_row)
        row = cur.execute(
            "SELECT q.id, q.concept_id, q.note_id, q.box"
            " FROM quiz_questions q JOIN concepts c ON c.id = q.concept_id"
            " WHERE q.id = %s AND c.subject = %s FOR UPDATE OF q",
            (question_id, subject.id),
        ).fetchone()
        if row is None:
            raise question_not_found(question_id)
        cur.execute(
            "INSERT INTO quiz_attempts"
            " (question_id, correct, learner_answer, attempted_at)"
            " VALUES (%s, %s, %s, %s)",
            (question_id, correct, answer, now),
        )
        box, next_review_at = schedule(row["box"], correct, now)
        cur.execute(
            "UPDATE quiz_questions SET box = %s, next_review_at = %s WHERE id = %s",
            (box, next_review_at, question_id),
        )
        store.refresh_score(conn, row["concept_id"])
        cur.execute(
            "UPDATE concepts SET updated_at = %s WHERE id = %s",
            (now, row["concept_id"]),
        )
        view = store.load_concept(conn, row["concept_id"], now)
        review_note = None
        if not correct and row["note_id"] is not None:
            note = next(n for n in view.concept.notes if n.id == row["note_id"])
            review_note = ReviewNote(id=note.id, text=note.text, sources=note.sources)
    return SubmitQuizResult(
        status="recorded",
        question_id=question_id,
        box=box,
        next_review_at=next_review_at,
        score=view.concept.score,
        best_score=view.progress.best_score,
        progress=view.progress,
        review_note=review_note,
    )
