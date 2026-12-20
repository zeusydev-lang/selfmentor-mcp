"""Unit tests for the next_step templates."""

from pathlib import Path

import pytest

from selfmentor_mcp.guidance import next_step
from selfmentor_mcp.models import Candidate
from selfmentor_mcp.subjects import Subject, active_subject


@pytest.fixture
def subject(subjects_file: Path) -> Subject:
    return active_subject()


RAG = Candidate(id=4, title="Retrieval-Augmented Generation", category="rag")
VDB = Candidate(id=7, title="Vector database", category="data")


def test_found_gives_recall_first(subject: Subject) -> None:
    step = next_step("found", "rag", subject, [], title=RAG.title, concept_id=4)
    assert step.action == "recall_first"
    text = step.instructions
    assert "own words first" in text
    assert "only from the learner's saved notes" in text
    assert "record_recall with concept_id 4" in text
    assert text.index("recall") < text.index("Summarize") < text.index("record_recall")


def test_close_gives_show_with_alias_offer(subject: Subject) -> None:
    step = next_step("close", "R.A.G.", subject, [RAG], title=RAG.title, concept_id=4)
    assert step.action == "show"
    assert "confirm" in step.instructions
    assert 'add "R.A.G." as an alias with add_note' in step.instructions
    assert "only from the learner's saved notes" in step.instructions


def test_several_gives_show_listing_candidates(subject: Subject) -> None:
    step = next_step("several", "vector", subject, [RAG, VDB])
    assert step.action == "show"
    assert '"Vector database" (concept 7)' in step.instructions
    assert "confirm which one" in step.instructions
    assert "alias" not in step.instructions


def test_not_found_gives_save_new(subject: Subject) -> None:
    step = next_step("not_found", "how do volcanoes work", subject, [])
    assert step.action == "save_new"
    text = step.instructions
    assert text.index("Scope check first") < text.index("save_concept")
    assert "AI Engineering" in text and "llm-fundamentals" in text
    assert "out of scope" in text
    assert "as it stands" in text and "fill the gaps" in text
    assert "learner's version" in text and "Claude version" in text
    assert "At least one source is required" in text
    assert "acronym and the expanded form" in text
    assert "quiz questions" in text
    assert "not from your own knowledge" in text
