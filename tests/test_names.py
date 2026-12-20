"""Tests for name normalization and derived acronyms."""

import pytest

from selfmentor_mcp.names import initials, normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  PHOTOSYNTHESIS ", "photosynthesis"),
        ("Retrieval  Augmented\tGeneration", "retrieval augmented generation"),
        ("RAG", "rag"),
        ("Vector DB", "vector db"),
    ],
)
def test_normalize_ignores_case_and_whitespace(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_hyphens_split_words() -> None:
    assert initials("Retrieval-Augmented Generation") == {"rag"}


def test_small_words_give_a_second_form() -> None:
    assert initials("Mixture of Experts") == {"moe", "me"}


def test_no_small_words_gives_one_form() -> None:
    assert initials("Large Language Model") == {"llm"}


def test_case_and_punctuation_are_ignored() -> None:
    assert initials("Reinforcement Learning from Human Feedback") == {"rlfhf"}
    assert initials("  low-rank  ADAPTATION (LoRA) ") == {"lral"}


@pytest.mark.parametrize("name", ["Embeddings", "RAG", "  transformer  ", ""])
def test_single_words_give_no_initials(name: str) -> None:
    assert initials(name) == set()


def test_one_letter_forms_are_dropped() -> None:
    # Skipping "the" leaves one word, which is too short to be an acronym.
    assert initials("The Transformer") == {"tt"}
