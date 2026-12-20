"""Structured errors that every tool returns as a JSON object."""

from typing import Any, Literal

from pydantic import ValidationError

ErrorCode = Literal[
    "invalid_input",
    "missing_sources",
    "out_of_scope",
    "duplicate_concept",
    "possible_duplicate",
    "concept_not_found",
    "question_not_found",
    "storage_unavailable",
]


class SelfMentorError(Exception):
    """A failure caused by the caller's input, a missing record, or the database."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        field: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        """The JSON body of the error result. Empty optional parts are left out."""
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        if self.details is not None:
            body["details"] = self.details
        return body


def field_path(loc: tuple[int | str, ...]) -> str:
    """A pydantic error location as a dotted path, such as `note.sources.0`."""
    return ".".join(str(part) for part in loc)


def invalid_input(error: ValidationError) -> SelfMentorError:
    """An `invalid_input` error naming every field that failed validation.

    Messages are pydantic's rule text ("String should have at most 120
    characters"), never the rejected values, which are the caller's data.
    """
    problems = [
        {"field": field_path(item["loc"]), "message": item["msg"]}
        for item in error.errors()
    ]
    first = problems[0]
    message = f"{first['field']}: {first['message']}"
    if len(problems) > 1:
        message += f" (and {len(problems) - 1} more)"
    return SelfMentorError(
        "invalid_input", message, field=first["field"], details=problems
    )
