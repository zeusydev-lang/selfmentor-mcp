"""Database tests for near-match candidates and search statuses."""

from pathlib import Path
from typing import Any

import psycopg
import pytest

from selfmentor_mcp import search, store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import NoteIn
from selfmentor_mcp.subjects import Subject, active_subject

pytestmark = pytest.mark.db


@pytest.fixture
def subject(subjects_file: Path) -> Subject:
    return active_subject()


@pytest.fixture
def save(db_conn: psycopg.Connection, subject: Subject, clock: Any) -> Any:
    def _save(
        title: str, category: str = "rag", text: str | None = None, **kw: Any
    ) -> int:
        note = NoteIn(
            text=text or f"My notes on {title}.", author="learner", sources=["course"]
        )
        kw.setdefault("confirm_new", True)  # these tests seed similar names on purpose
        view = store.save_concept(
            db_conn,
            subject,
            title=title,
            category=category,
            note=note,
            now=clock(),
            **kw,
        )
        return view.concept.id

    return _save


@pytest.fixture
def near(db_conn: psycopg.Connection, subject: Subject) -> Any:
    def _near(text: str) -> list[str]:
        return [c.title for c in search.candidates(db_conn, subject.id, text)]

    return _near


@pytest.fixture
def find(db_conn: psycopg.Connection, subject: Subject, clock: Any) -> Any:
    def _find(query: str) -> search.SearchOutcome:
        return search.find(db_conn, subject, query, clock())

    return _find


def test_compact() -> None:
    assert search.compact(" R.A.G. ") == "rag"
    assert search.compact("Mixture-of Experts") == "mixtureofexperts"


# --- candidates ---------------------------------------------------------------


def test_typo_finds_the_name(save: Any, near: Any) -> None:
    save("Embeddings", category="embeddings")
    assert near("embedings") == ["Embeddings"]


def test_acronym_finds_the_expanded_title(save: Any, near: Any) -> None:
    save("Retrieval-Augmented Generation")
    save("Reranking")
    assert near("RAG") == ["Retrieval-Augmented Generation"]
    assert near("r.a.g.") == ["Retrieval-Augmented Generation"]


def test_small_word_acronym(save: Any, near: Any) -> None:
    save("Mixture of Experts", category="llm-fundamentals")
    assert near("MoE") == ["Mixture of Experts"]
    assert near("ME") == ["Mixture of Experts"]


def test_word_in_two_names(save: Any, near: Any) -> None:
    save("Vector database", category="data")
    save("Vector search")
    save("Reranking")
    assert sorted(near("vector")) == ["Vector database", "Vector search"]


def test_full_text_in_a_note(save: Any, near: Any) -> None:
    save("Reranking", text="A cross-encoder scores each query and passage pair.")
    save("Embeddings", category="embeddings")
    assert near("cross-encoder") == ["Reranking"]


def test_alias_counts_as_a_name(save: Any, near: Any) -> None:
    save("Retrieval-Augmented Generation", aliases=["Retrieval augmented gen"])
    assert near("retreival augmented") == ["Retrieval-Augmented Generation"]


def test_unrelated_text_has_no_candidates(save: Any, near: Any) -> None:
    for title in ["Retrieval-Augmented Generation", "Reranking", "Embeddings"]:
        save(title)
    assert near("how do volcanoes work") == []
    assert near("photosynthesis") == []


def test_name_match_ranks_above_full_text(save: Any, near: Any) -> None:
    save("Chunking", text="Split documents before you embed them.")
    save("Embeddings", category="embeddings")
    assert near("embedings")[0] == "Embeddings"


def test_at_most_five_candidates(save: Any, near: Any) -> None:
    for i in range(7):
        save(f"Vector index {i}")
    assert len(near("vector index")) == 5


def test_other_subjects_are_ignored(
    save: Any, near: Any, db_conn: psycopg.Connection
) -> None:
    save("Embeddings", category="embeddings")
    db_conn.execute("UPDATE concepts SET subject = 'biology'")
    db_conn.execute("UPDATE concept_names SET subject = 'biology'")
    assert near("embedings") == []


# --- find ---------------------------------------------------------------------


def test_match_by_title(save: Any, find: Any) -> None:
    concept_id = save("Retrieval-Augmented Generation")
    outcome = find("retrieval-augmented generation")
    assert outcome.status == "found"
    assert outcome.view.concept.id == concept_id
    assert outcome.candidates == []


def test_match_by_alias(save: Any, find: Any) -> None:
    save("Retrieval-Augmented Generation", aliases=["RAG"])
    assert find("rag").status == "found"


def test_normalized_query(save: Any, find: Any) -> None:
    save("Embeddings", category="embeddings")
    assert find("  EMBEDDINGS ").status == "found"


def test_initials_never_give_found(save: Any, find: Any) -> None:
    save("Retrieval-Augmented Generation")
    outcome = find("RAG")
    assert outcome.status == "close"
    assert outcome.view.concept.title == "Retrieval-Augmented Generation"
    assert [c.title for c in outcome.candidates] == ["Retrieval-Augmented Generation"]


def test_several(save: Any, find: Any) -> None:
    save("Vector database", category="data")
    save("Vector search")
    outcome = find("vector")
    assert (outcome.status, outcome.view) == ("several", None)
    assert {c.category for c in outcome.candidates} == {"data", "rag"}


def test_not_found(save: Any, find: Any) -> None:
    save("Embeddings", category="embeddings")
    outcome = find("how do volcanoes work")
    assert (outcome.status, outcome.view, outcome.candidates) == ("not_found", None, [])


def test_blank_query(find: Any) -> None:
    with pytest.raises(SelfMentorError) as caught:
        find("   ")
    assert (caught.value.code, caught.value.field) == ("invalid_input", "query")
