"""Structured errors that every tool returns as a JSON object."""

from typing import Any, Literal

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


class PulsarError(Exception):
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
