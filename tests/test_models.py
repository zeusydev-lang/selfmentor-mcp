"""Tests for the tool input limits and the output models."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError, validate_call

from selfmentor_mcp.errors import invalid_input
from selfmentor_mcp.models import (
    Aliases,
    Category,
    Concept,
    ConceptId,
    Gaps,
    Grade,
    LearnerAnswer,
    Name,
    Note,
    NoteIn,
    NoteText,
    Progress,
    Query,
    QuestionId,
    QuizLimit,
    QuizQuestions,
    QuizTarget,
    RecallText,
    RelatedRefs,
    SearchResult,
    Sources,
    SubjectInfo,
)

# Stubs with the tools' parameters. The SDK validates arguments the same way,
# so the field paths here are the ones a caller sees.


@validate_call
def search_knowledge(query: Query) -> None: ...


@validate_call
def save_concept(
    title: Name,
    category: Category,
    note: NoteIn,
    aliases: Aliases | None = None,
    related: RelatedRefs | None = None,
    quiz_questions: QuizQuestions | None = None,
    confirm_new: bool = False,
) -> None: ...


@validate_call
def add_note(
    concept_id: ConceptId,
    text: NoteText | None = None,
    sources: Sources | None = None,
    aliases: Aliases | None = None,
) -> None: ...


@validate_call
def get_quiz(target: QuizTarget, limit: QuizLimit = 10) -> None: ...


@validate_call
def submit_quiz_result(
    question_id: QuestionId, correct: bool, learner_answer: LearnerAnswer | None = None
) -> None: ...


@validate_call
def record_recall(
    concept_id: ConceptId,
    grade: Grade,
    gaps: Gaps,
    recall_text: RecallText | None = None,
) -> None: ...


NOTE = {
    "text": "Retrieve, then generate.",
    "author": "learner",
    "sources": ["Lewis 2020"],
}
QUESTION = {"question": "What does R stand for?", "answer": "Retrieval"}


def _save(**overrides: Any) -> None:
    args: dict[str, Any] = {"title": "RAG", "category": "rag", "note": NOTE}
    save_concept(**{**args, **overrides})


def _rejected(call: Any, **kwargs: Any) -> tuple[str, str]:
    """The first field path and message of a rejected call."""
    with pytest.raises(ValidationError) as caught:
        call(**kwargs)
    error = invalid_input(caught.value)
    assert error.code == "invalid_input"
    return error.field or "", error.message


def test_valid_calls_pass() -> None:
    search_knowledge(query="rag")
    _save(
        aliases=["Retrieval-Augmented Generation"],
        related=[3, "Embeddings"],
        quiz_questions=[{**QUESTION, "choices": ["Retrieval", "Reranking"]}],
    )
    add_note(concept_id=1, aliases=["rag"])
    get_quiz(target="due", limit=20)
    get_quiz(target=7)
    submit_quiz_result(question_id=1, correct=True, learner_answer="x" * 1000)
    record_recall(concept_id=1, grade="partial", gaps=[], recall_text="x" * 8000)


@pytest.mark.parametrize(
    ("overrides", "field", "limit"),
    [
        ({"title": ""}, "title", "at least 1 character"),
        ({"title": "x" * 121}, "title", "at most 120 characters"),
        ({"aliases": ["a"] * 11}, "aliases", "at most 10 items"),
        ({"aliases": ["ok", "x" * 121]}, "aliases.1", "at most 120 characters"),
        ({"related": [1] * 11}, "related", "at most 10 items"),
        ({"quiz_questions": [QUESTION] * 21}, "quiz_questions", "at most 20 items"),
        (
            {"note": {**NOTE, "text": "x" * 8001}},
            "note.text",
            "at most 8000 characters",
        ),
        ({"note": {**NOTE, "sources": ["s"] * 11}}, "note.sources", "at most 10 items"),
        ({"note": {**NOTE, "sources": ["x" * 501]}}, "note.sources.0", "at most 500"),
        (
            {"quiz_questions": [{**QUESTION, "question": "x" * 1001}]},
            "quiz_questions.0.question",
            "at most 1000 characters",
        ),
        (
            {"quiz_questions": [QUESTION, {**QUESTION, "answer": "x" * 1001}]},
            "quiz_questions.1.answer",
            "at most 1000 characters",
        ),
        (
            {"quiz_questions": [{**QUESTION, "choices": ["Retrieval"]}]},
            "quiz_questions.0.choices",
            "at least 2 items",
        ),
        (
            {"quiz_questions": [{**QUESTION, "choices": ["c"] * 7}]},
            "quiz_questions.0.choices",
            "at most 6 items",
        ),
        (
            {"quiz_questions": [{**QUESTION, "choices": ["Retrieval", "x" * 201]}]},
            "quiz_questions.0.choices.1",
            "at most 200 characters",
        ),
    ],
)
def test_save_concept_limits(overrides: dict[str, Any], field: str, limit: str) -> None:
    got_field, message = _rejected(_save, **overrides)
    assert got_field == field
    assert limit in message


def test_unknown_author_names_author() -> None:
    field, _ = _rejected(_save, note={**NOTE, "author": "teacher"})
    assert field == "note.author"


def test_unknown_note_field_is_rejected() -> None:
    field, _ = _rejected(_save, note={**NOTE, "verfied": True})
    assert field == "note.verfied"


def test_message_counts_further_problems() -> None:
    _, message = _rejected(_save, title="", category="")
    assert message.endswith("(and 1 more)")


def test_add_note_text_limit_names_text() -> None:
    field, message = _rejected(add_note, concept_id=1, text="x" * 8001)
    assert (field, "at most 8000 characters" in message) == ("text", True)


@pytest.mark.parametrize(
    ("call", "kwargs", "field"),
    [
        (search_knowledge, {"query": ""}, "query"),
        (get_quiz, {"target": "due", "limit": 50}, "limit"),
        (get_quiz, {"target": "due", "limit": 0}, "limit"),
        (
            submit_quiz_result,
            {"question_id": 1, "correct": False, "learner_answer": "x" * 1001},
            "learner_answer",
        ),
        (record_recall, {"concept_id": 1, "grade": "great", "gaps": []}, "grade"),
        (
            record_recall,
            {"concept_id": 1, "grade": "solid", "gaps": ["g"] * 11},
            "gaps",
        ),
        (record_recall, {"concept_id": 1, "grade": "solid", "gaps": [""]}, "gaps.0"),
        (
            record_recall,
            {"concept_id": 1, "grade": "solid", "gaps": ["x" * 301]},
            "gaps.0",
        ),
        (
            record_recall,
            {"concept_id": 1, "grade": "solid", "gaps": [], "recall_text": "x" * 8001},
            "recall_text",
        ),
    ],
)
def test_other_tool_limits(call: Any, kwargs: dict[str, Any], field: str) -> None:
    got_field, _ = _rejected(call, **kwargs)
    assert got_field == field


def test_quiz_target_other_than_due_names_target() -> None:
    for bad in ("soon", 0, None):
        field, message = _rejected(get_quiz, target=bad)
        assert field == "target"
        assert message == 'target: target must be a concept id or "due"'


def test_search_result_serializes_to_json() -> None:
    now = datetime(2026, 1, 1, 9, tzinfo=UTC)
    note = Note(
        id=1, text="t", author="claude", sources=["s"], verified=False, created_at=now
    )
    concept = Concept(
        id=1,
        subject="ai-engineering",
        title="RAG",
        category="rag",
        aliases=[],
        notes=[note],
        sources=["s"],
        score=0.75,
        has_quiz=True,
        verified=False,
        created_at=now,
        updated_at=now,
    )
    progress = Progress(
        quiz_attempts=0,
        best_score=None,
        due_for_review=False,
        next_review_at=None,
        last_attempt_at=None,
        recall_count=0,
        last_recalled_at=None,
        last_recall_grade=None,
    )
    result = SearchResult(
        status="found",
        subject=SubjectInfo(
            id="ai-engineering", name="AI", description="d", categories=["rag"]
        ),
        concept=concept,
        progress=progress,
        candidates=[],
        related=[],
        next_step={"action": "recall_first", "instructions": "Ask first."},
    )
    body = result.model_dump(mode="json")
    assert body["concept"]["score"] == 0.75
    assert body["concept"]["notes"][0]["created_at"] == "2026-01-01T09:00:00Z"
    assert SearchResult.model_json_schema()["properties"]["status"]["enum"] == [
        "found",
        "close",
        "several",
        "not_found",
    ]
