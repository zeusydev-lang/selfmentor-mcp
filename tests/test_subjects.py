"""Tests for loading the subjects config."""

from pathlib import Path

import pytest

from selfmentor_mcp.subjects import (
    DEFAULT_SUBJECTS_FILE,
    SubjectConfigError,
    active_subject,
    load_subjects,
    subjects_path,
)

NINE_CATEGORIES = (
    "llm-fundamentals",
    "prompting",
    "rag",
    "embeddings",
    "agents",
    "evals",
    "safety",
    "mlops",
    "data",
)

VALID = """\
[[subjects]]
id = "ai-engineering"
name = "AI Engineering"
description = "Building on LLMs."
categories = {categories}
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "subjects.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_shipped_config_has_ai_engineering_with_nine_categories(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SELFMENTOR_SUBJECTS_FILE", raising=False)
    assert subjects_path() == DEFAULT_SUBJECTS_FILE
    subject = active_subject()
    assert subject.id == "ai-engineering"
    assert subject.name == "AI Engineering"
    assert subject.description
    assert subject.categories == NINE_CATEGORIES


def test_env_var_overrides_the_file(subjects_file: Path) -> None:
    assert subjects_path() == subjects_file
    assert active_subject().categories == NINE_CATEGORIES


def test_added_category_is_picked_up(tmp_path: Path) -> None:
    categories = [*NINE_CATEGORIES, "interpretability"]
    path = _write(tmp_path, VALID.format(categories=categories).replace("'", '"'))
    assert "interpretability" in active_subject(path).categories


def test_malformed_toml_is_a_config_error(tmp_path: Path) -> None:
    path = _write(tmp_path, '[[subjects]]\nid = "ai-engineering\n')
    with pytest.raises(SubjectConfigError, match="isn't valid TOML"):
        load_subjects(path)


def test_missing_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(SubjectConfigError, match="not found"):
        load_subjects(tmp_path / "nope.toml")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "subjects: Field required"),
        (VALID.format(categories="[]"), "subjects.0.categories"),
        (VALID.format(categories='["RAG Stuff"]'), "subjects.0.categories.0"),
        (VALID.format(categories='["rag", "rag"]'), "listed twice: rag"),
        (
            VALID.replace('"AI Engineering"', '"  "').format(categories='["rag"]'),
            "name",
        ),
        (
            VALID.format(categories='["rag"]') + VALID.format(categories='["data"]'),
            "subjects: List should have at most 1 item",
        ),
        (VALID.format(categories='["rag"]') + 'colour = "blue"\n', "colour"),
    ],
)
def test_rule_breaks_are_config_errors(tmp_path: Path, text: str, problem: str) -> None:
    with pytest.raises(SubjectConfigError, match="is invalid") as caught:
        load_subjects(_write(tmp_path, text))
    assert problem in str(caught.value)
