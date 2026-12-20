"""Study subjects, loaded from `subjects.toml`.

The database stores a concept's subject and category as plain text; the config
file is the only list of what's allowed. Phase 1 supports exactly one subject,
which is active for every tool.
"""

import os
import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)

from selfmentor_mcp.db import PROJECT_ROOT
from selfmentor_mcp.errors import field_path

SUBJECTS_FILE_VAR = "SELFMENTOR_SUBJECTS_FILE"
DEFAULT_SUBJECTS_FILE = PROJECT_ROOT / "subjects.toml"

# Lower-case words joined by hyphens, such as `llm-fundamentals`.
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SubjectConfigError(Exception):
    """The subjects file is missing, isn't valid TOML, or breaks a rule."""


class Subject(BaseModel):
    """One study subject and the categories its concepts may use."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Slug
    name: Text
    description: Text
    categories: tuple[Slug, ...] = Field(min_length=1)

    @field_validator("categories")
    @classmethod
    def _no_repeats(cls, categories: tuple[str, ...]) -> tuple[str, ...]:
        repeated = sorted({c for c in categories if categories.count(c) > 1})
        if repeated:
            raise ValueError(f"categories are listed twice: {', '.join(repeated)}")
        return categories


class _SubjectsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subjects: list[Subject] = Field(min_length=1, max_length=1)


def subjects_path() -> Path:
    """The config file in use: `SELFMENTOR_SUBJECTS_FILE` if set, else the repo's."""
    override = os.environ.get(SUBJECTS_FILE_VAR, "").strip()
    return Path(override) if override else DEFAULT_SUBJECTS_FILE


def load_subjects(path: Path | None = None) -> list[Subject]:
    """Read and validate the subjects file."""
    path = path or subjects_path()
    try:
        with path.open("rb") as file:
            raw = tomllib.load(file)
    except FileNotFoundError:
        raise SubjectConfigError(f"Subjects file not found: {path}") from None
    except tomllib.TOMLDecodeError as error:
        raise SubjectConfigError(
            f"Subjects file {path} isn't valid TOML: {error}"
        ) from None
    try:
        return _SubjectsFile.model_validate(raw).subjects
    except ValidationError as error:
        problems = "; ".join(
            f"{field_path(item['loc']) or 'file'}: {item['msg']}"
            for item in error.errors()
        )
        raise SubjectConfigError(
            f"Subjects file {path} is invalid: {problems}"
        ) from None


def active_subject(path: Path | None = None) -> Subject:
    """The subject every tool works in. Phase 1 has exactly one."""
    return load_subjects(path)[0]
