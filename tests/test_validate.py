"""Pure tests for validate_write: the write rules that need no database."""

from typing import Any

import pytest

from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import QuizQuestionIn
from selfmentor_mcp.store import validate_write

NOTE = {
    "text": "Retrieve, then generate.",
    "author": "learner",
    "sources": ["Lewis 2020"],
}


def _save(**overrides: Any) -> Any:
    args: dict[str, Any] = {
        "new": True,
        "title": "Retrieval-Augmented Generation",
        "category": "rag",
        "note_field": "note.",
        **NOTE,
    }
    return validate_write(**{**args, **overrides})


def _add(**kwargs: Any) -> Any:
    return validate_write(new=False, **kwargs)


def _error(call: Any, **kwargs: Any) -> SelfMentorError:
    with pytest.raises(SelfMentorError) as caught:
        call(**kwargs)
    return caught.value


def _q(**kwargs: Any) -> QuizQuestionIn:
    return QuizQuestionIn(**{"question": "What is R?", "answer": "Retrieval", **kwargs})


def test_valid_save_is_cleaned() -> None:
    write = _save(
        title="  Retrieval-Augmented Generation ",
        category=" RAG ",
        sources=["  Lewis 2020 ", " ", "Lewis 2020", "blog"],
        aliases=["RAG", "rag ", "retrieval-augmented generation"],
        related=["Embeddings", " embeddings", 3, 3],
    )
    assert write.title == "Retrieval-Augmented Generation"
    assert write.category == "rag"
    assert write.note.sources == ["Lewis 2020", "blog"]
    assert [a.value for a in write.aliases] == ["RAG"]
    assert [r.value for r in write.related] == ["Embeddings", 3]
    assert [r.field for r in write.related] == ["related.0", "related.2"]


def test_claude_author_is_accepted() -> None:
    assert _save(author="claude").note.author == "claude"


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": ""}, "title"),
        ({"title": "   "}, "title"),
        ({"category": " "}, "category"),
        ({"text": None}, "note"),
        ({"text": "  "}, "note.text"),
        ({"author": "teacher"}, "note.author"),
        ({"author": None}, "note.author"),
        ({"aliases": ["RAG", " "]}, "aliases.1"),
        ({"related": [""]}, "related.0"),
        ({"quiz_questions": [_q(question=" ")]}, "quiz_questions.0.question"),
        ({"quiz_questions": [_q(), _q(answer=" ")]}, "quiz_questions.1.answer"),
        (
            {"quiz_questions": [_q(choices=["Retrieval", " "])]},
            "quiz_questions.0.choices.1",
        ),
    ],
)
def test_save_rule_breaks_are_invalid_input(
    overrides: dict[str, Any], field: str
) -> None:
    error = _error(_save, **overrides)
    assert (error.code, error.field) == ("invalid_input", field)


@pytest.mark.parametrize("sources", [[], ["  "], None])
def test_note_without_a_real_source_is_missing_sources(sources: Any) -> None:
    error = _error(_save, sources=sources)
    assert (error.code, error.field) == ("missing_sources", "note.sources")


def test_answer_must_be_among_choices() -> None:
    bad = _q(
        question="Similarity?", answer="euclidean", choices=["cosine", "dot product"]
    )
    error = _error(_save, quiz_questions=[_q(), bad])
    assert (error.code, error.field) == ("invalid_input", "quiz_questions.1.choices")


def test_answer_matching_a_choice_ignores_case() -> None:
    write = _save(
        quiz_questions=[_q(answer="cosine", choices=["Cosine", "Dot product"])]
    )
    assert write.quiz_questions[0].choices == ["Cosine", "Dot product"]


def test_add_alias_only() -> None:
    write = _add(aliases=["retrieval augmented gen"])
    assert write.note is None
    assert [a.value for a in write.aliases] == ["retrieval augmented gen"]


def test_add_with_nothing_to_add_is_invalid_input() -> None:
    assert _error(_add).code == "invalid_input"
    assert (
        _error(_add, aliases=[], related=[], quiz_questions=[]).code == "invalid_input"
    )


def test_added_note_with_blank_sources_is_missing_sources() -> None:
    error = _error(_add, text="More detail.", author="learner", sources=["  "])
    assert (error.code, error.field) == ("missing_sources", "sources")


def test_added_note_names_top_level_fields() -> None:
    assert _error(_add, text=" ", author="learner", sources=["s"]).field == "text"
    assert _error(_add, text="t", sources=["s"]).field == "author"


@pytest.mark.parametrize(
    "extra", [{"author": "learner"}, {"sources": ["s"]}, {"verified": True}]
)
def test_note_fields_without_text_are_invalid(extra: dict[str, Any]) -> None:
    error = _error(_add, aliases=["x"], **extra)
    assert (error.code, error.field) == ("invalid_input", next(iter(extra)))
