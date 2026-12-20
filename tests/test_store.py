"""Database tests for saving, adding to and loading concepts."""

from pathlib import Path
from typing import Any

import psycopg
import pytest

from selfmentor_mcp import store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import NoteIn, QuizQuestionIn
from selfmentor_mcp.store import ConceptView
from selfmentor_mcp.subjects import Subject, active_subject

pytestmark = pytest.mark.db


@pytest.fixture
def subject(subjects_file: Path) -> Subject:
    return active_subject()


def _note(text: str = "Retrieve passages, then generate.", **kwargs: Any) -> NoteIn:
    return NoteIn(
        **{"text": text, "author": "learner", "sources": ["Lewis 2020"], **kwargs}
    )


def _q(
    question: str = "What does R stand for?", answer: str = "Retrieval"
) -> QuizQuestionIn:
    return QuizQuestionIn(question=question, answer=answer)


@pytest.fixture
def save(db_conn: psycopg.Connection, subject: Subject, clock: Any) -> Any:
    def _save(title: str, category: str = "rag", **kwargs: Any) -> ConceptView:
        kwargs.setdefault("note", _note())
        return store.save_concept(
            db_conn, subject, title=title, category=category, now=clock(), **kwargs
        )

    return _save


@pytest.fixture
def add(db_conn: psycopg.Connection, subject: Subject, clock: Any) -> Any:
    def _add(concept_id: int, **kwargs: Any) -> ConceptView:
        return store.add_note(db_conn, subject, concept_id, now=clock(), **kwargs)

    return _add


def _count(conn: psycopg.Connection, table: str) -> int:
    row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
    assert row is not None
    return row[0]


def _error(call: Any, *args: Any, **kwargs: Any) -> SelfMentorError:
    with pytest.raises(SelfMentorError) as caught:
        call(*args, **kwargs)
    return caught.value


# --- save_concept -------------------------------------------------------------


def test_valid_save(save: Any, clock: Any) -> None:
    view = save("Retrieval-Augmented Generation", aliases=["RAG"])
    concept = view.concept
    assert concept.id >= 1
    assert concept.subject == "ai-engineering"
    assert concept.aliases == ["RAG"]
    assert [n.author for n in concept.notes] == ["learner"]
    assert concept.notes[0].created_at == clock()
    assert concept.sources == ["Lewis 2020"]
    assert (concept.has_quiz, concept.score, concept.verified) == (False, None, False)
    assert view.progress.best_score is None
    assert view.progress.due_for_review is False
    assert view.related == []


def test_claude_author_is_stored(save: Any) -> None:
    view = save("Embeddings", category="embeddings", note=_note(author="claude"))
    assert view.concept.notes[0].author == "claude"


def test_initials_are_stored(save: Any, db_conn: psycopg.Connection) -> None:
    save("Mixture of Experts", category="llm-fundamentals")
    forms = {r[0] for r in db_conn.execute("SELECT initials FROM concept_initials")}
    assert forms == {"moe", "me"}


def test_category_outside_subject_is_out_of_scope(save: Any, db_conn: Any) -> None:
    error = _error(save, "Photosynthesis", category="biology")
    assert error.code == "out_of_scope"
    assert error.details["categories"] == list(active_subject().categories)
    assert _count(db_conn, "concepts") == 0


def test_duplicate_title_is_rejected(save: Any, db_conn: psycopg.Connection) -> None:
    first = save("Retrieval-Augmented Generation").concept
    error = _error(save, "retrieval-augmented   generation ")
    assert error.code == "duplicate_concept"
    assert error.details == {"concept_id": first.id, "title": first.title}
    assert "add_note" in error.message
    assert _count(db_conn, "concepts") == 1


def test_alias_clashing_with_another_title_is_rejected(save: Any) -> None:
    save("RAG")
    error = _error(save, "Retrieval-Augmented Generation", aliases=["Rag"])
    assert (error.code, error.field) == ("duplicate_concept", "aliases.0")


def test_unknown_related_title_is_named(save: Any, db_conn: psycopg.Connection) -> None:
    error = _error(save, "Reranking", related=["Vector magic"])
    assert (error.code, error.field) == ("invalid_input", "related.0")
    assert "Vector magic" in error.message
    assert _count(db_conn, "concepts") == 0


def test_link_works_both_ways(
    save: Any, db_conn: psycopg.Connection, clock: Any
) -> None:
    embeddings = save("Embeddings", category="embeddings").concept
    rag = save("Retrieval-Augmented Generation", related=["embeddings"]).concept
    assert store.load_concept(db_conn, rag.id, clock()).related[0].id == embeddings.id
    back = store.load_concept(db_conn, embeddings.id, clock()).related
    assert [(r.id, r.link) for r in back] == [(rag.id, "explicit")]


def test_link_by_id(save: Any) -> None:
    embeddings = save("Embeddings", category="embeddings").concept
    view = save("Vector database", category="data", related=[embeddings.id])
    assert [r.title for r in view.related] == ["Embeddings"]


def test_link_to_itself_is_rejected(save: Any) -> None:
    error = _error(save, "Reranking", aliases=["Rerank"], related=["rerank"])
    assert (error.code, error.field) == ("invalid_input", "related.0")


def test_questions_are_tied_to_the_first_note(
    save: Any, db_conn: Any, clock: Any
) -> None:
    view = save("Reranking", quiz_questions=[_q(), _q("Why rerank?", "Precision")])
    rows = db_conn.execute(
        "SELECT note_id, box, next_review_at FROM quiz_questions"
    ).fetchall()
    note_id = view.concept.notes[0].id
    assert rows == [(note_id, 1, clock()), (note_id, 1, clock())]
    assert (view.concept.has_quiz, view.concept.score) == (True, 0.0)
    progress = view.progress
    assert (progress.quiz_attempts, progress.best_score) == (0, 0.0)
    assert (progress.due_for_review, progress.last_attempt_at) == (True, None)


def test_failed_question_insert_rolls_back_everything(
    save: Any, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any) -> None:
        raise psycopg.errors.CheckViolation("question insert failed")

    monkeypatch.setattr(store, "_insert_questions", broken)
    with pytest.raises(psycopg.errors.CheckViolation):
        save("Reranking", aliases=["Rerank"], quiz_questions=[_q()])
    for table in (
        "concepts",
        "concept_names",
        "notes",
        "note_sources",
        "concept_initials",
    ):
        assert _count(db_conn, table) == 0, table


# --- load_concept -------------------------------------------------------------


def test_combined_sources_have_no_duplicates(save: Any, add: Any) -> None:
    concept = save("Retrieval-Augmented Generation").concept
    view = add(
        concept.id,
        text="Retrieval grounds the answer.",
        author="claude",
        sources=["lewis 2020", "https://example.com/rag-blog"],
    )
    assert view.concept.sources == ["Lewis 2020", "https://example.com/rag-blog"]
    assert view.concept.notes[1].sources == [
        "lewis 2020",
        "https://example.com/rag-blog",
    ]


def test_verified_is_per_note(save: Any, add: Any) -> None:
    concept = save(
        "Embeddings", category="embeddings", note=_note(verified=True)
    ).concept
    assert concept.verified is True
    view = add(
        concept.id, text="Unchecked detail.", author="learner", sources=["notes"]
    )
    assert [n.verified for n in view.concept.notes] == [True, False]
    assert view.concept.verified is False


def test_explicit_links_come_before_category_fill(
    save: Any, db_conn: psycopg.Connection, clock: Any
) -> None:
    embeddings = save("Embeddings", category="embeddings").concept
    others = []
    for title in ["Reranking", "Chunking", "Hybrid search", "Query rewriting", "HyDE"]:
        clock.advance(minutes=1)
        others.append(save(title).concept)
    clock.advance(minutes=1)
    rag = save("Retrieval-Augmented Generation", related=[embeddings.id]).concept
    related = store.load_concept(db_conn, rag.id, clock()).related
    assert [(r.title, r.link) for r in related] == [
        ("Embeddings", "explicit"),
        ("HyDE", "category"),
        ("Query rewriting", "category"),
        ("Hybrid search", "category"),
        ("Chunking", "category"),
    ]


def test_unknown_id_is_concept_not_found(
    db_conn: psycopg.Connection, clock: Any
) -> None:
    error = _error(store.load_concept, db_conn, 999, clock())
    assert error.code == "concept_not_found"


# --- add_note -----------------------------------------------------------------


def test_alias_only(save: Any, add: Any, db_conn: psycopg.Connection) -> None:
    concept = save("Retrieval-Augmented Generation").concept
    view = add(concept.id, aliases=["retrieval augmented gen"])
    assert view.concept.aliases == ["retrieval augmented gen"]
    assert len(view.concept.notes) == 1
    forms = {r[0] for r in db_conn.execute("SELECT initials FROM concept_initials")}
    assert forms == {"rag"}


def test_own_alias_again_is_ignored(save: Any, add: Any) -> None:
    concept = save("Retrieval-Augmented Generation", aliases=["RAG"]).concept
    assert add(concept.id, aliases=["rag"]).concept.aliases == ["RAG"]


def test_second_note_is_appended(save: Any, add: Any, clock: Any) -> None:
    concept = save("Embeddings", category="embeddings").concept
    clock.advance(hours=1)
    view = add(
        concept.id, text="Vectors for meaning.", author="learner", sources=["course"]
    )
    notes = view.concept.notes
    assert [n.text for n in notes] == [
        "Retrieve passages, then generate.",
        "Vectors for meaning.",
    ]
    assert notes[0].created_at < notes[1].created_at
    assert view.concept.updated_at == clock()


def test_questions_tied_to_the_new_note(save: Any, add: Any, db_conn: Any) -> None:
    concept = save("Embeddings", category="embeddings").concept
    view = add(
        concept.id,
        text="Cosine similarity compares directions.",
        author="learner",
        sources=["course"],
        quiz_questions=[_q("Similarity?", "cosine"), _q("Range?", "-1 to 1")],
    )
    new_note = view.concept.notes[1].id
    rows = db_conn.execute(
        "SELECT note_id FROM quiz_questions ORDER BY position"
    ).fetchall()
    assert rows == [(new_note,), (new_note,)]


def test_questions_without_text_have_no_note(save: Any, add: Any, db_conn: Any) -> None:
    concept = save("Embeddings", category="embeddings").concept
    view = add(concept.id, quiz_questions=[_q()])
    assert db_conn.execute("SELECT note_id FROM quiz_questions").fetchall() == [(None,)]
    assert (view.concept.score, view.progress.best_score) == (0.0, 0.0)


def test_unknown_concept(add: Any) -> None:
    assert _error(add, 999, aliases=["x"]).code == "concept_not_found"


def test_alias_clash_with_another_concept(save: Any, add: Any, db_conn: Any) -> None:
    save("Retrieval-Augmented Generation", aliases=["RAG"])
    other = save("Retrieval-Augmented Fine-Tuning", confirm_new=True).concept
    error = _error(
        add, other.id, aliases=["rag"], text="t", author="learner", sources=["s"]
    )
    assert error.code == "duplicate_concept"
    assert _count(db_conn, "notes") == 2


def test_link_added_later(save: Any, add: Any) -> None:
    embeddings = save("Embeddings", category="embeddings").concept
    rag = save("Retrieval-Augmented Generation").concept
    view = add(rag.id, related=["Embeddings", embeddings.id])
    assert [(r.id, r.link) for r in view.related] == [(embeddings.id, "explicit")]
    assert _error(add, rag.id, related=[rag.id]).field == "related.0"


# --- near-duplicate guard -----------------------------------------------------


def test_acronym_of_an_existing_concept_is_possible_duplicate(
    save: Any, db_conn: psycopg.Connection
) -> None:
    rag = save("Retrieval-Augmented Generation").concept
    error = _error(save, "RAG")
    assert error.code == "possible_duplicate"
    assert error.details == {
        "candidates": [{"id": rag.id, "title": rag.title, "category": "rag"}]
    }
    assert "confirm_new" in error.message
    assert _count(db_conn, "concepts") == 1


def test_confirmed_as_new_is_saved(save: Any) -> None:
    save("Retrieval-Augmented Generation")
    view = save("RAG", confirm_new=True)
    assert view.concept.title == "RAG"


def test_guard_checks_aliases_too(save: Any) -> None:
    embeddings = save("Embeddings", category="embeddings").concept
    error = _error(
        save, "Vector representations", category="embeddings", aliases=["embedings"]
    )
    assert error.code == "possible_duplicate"
    assert [c["id"] for c in error.details["candidates"]] == [embeddings.id]


def test_unrelated_save_passes_the_guard(save: Any) -> None:
    save("Retrieval-Augmented Generation")
    assert save("Embeddings", category="embeddings").concept.title == "Embeddings"
