"""Input and output models for the six tools.

Input types carry the size limits as `Field` constraints, so the SDK rejects an
over-limit argument before a tool runs (as `invalid_input` naming the field
path). Domain rules, such as blank text, missing sources or an answer that isn't
among the choices, are checked afterwards by the tool code.

Output models give each tool its output schema.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)
from pydantic_core import PydanticCustomError

# --- Limits -----------------------------------------------------------------

MAX_NAME = 120
MAX_ALIASES = 10
MAX_RELATED = 10
MAX_QUIZ_QUESTIONS = 20
MAX_NOTE_TEXT = 8_000
MAX_SOURCES = 10
MAX_SOURCE = 500
MAX_QUESTION = 1_000
MAX_ANSWER = 1_000
MIN_CHOICES, MAX_CHOICES = 2, 6
MAX_CHOICE = 200
MAX_LEARNER_ANSWER = 1_000
MAX_GAPS = 10
MAX_GAP = 300
MAX_RECALL_TEXT = 8_000
QUIZ_LIMIT_DEFAULT, QUIZ_LIMIT_MAX = 10, 20

# --- Shared value types -----------------------------------------------------

Author = Literal["learner", "claude"]
Grade = Literal["missed", "partial", "solid"]
Status = Literal["found", "close", "several", "not_found"]
Action = Literal["recall_first", "show", "save_new"]
LinkKind = Literal["explicit", "category"]

ConceptId = Annotated[int, Field(ge=1)]
QuestionId = Annotated[int, Field(ge=1)]

# --- Input types ------------------------------------------------------------

Query = Annotated[str, Field(min_length=1)]
Name = Annotated[str, Field(min_length=1, max_length=MAX_NAME)]
Category = Annotated[str, Field(min_length=1, max_length=MAX_NAME)]
Aliases = Annotated[list[Name], Field(max_length=MAX_ALIASES)]
# A related concept is named by its id or by a title or alias.
RelatedRef = ConceptId | Name
RelatedRefs = Annotated[list[RelatedRef], Field(max_length=MAX_RELATED)]
NoteText = Annotated[str, Field(max_length=MAX_NOTE_TEXT)]
Source = Annotated[str, Field(max_length=MAX_SOURCE)]
# At least one non-blank source is a domain rule (`missing_sources`), not a size limit.
Sources = Annotated[list[Source], Field(max_length=MAX_SOURCES)]
Choice = Annotated[str, Field(max_length=MAX_CHOICE)]
LearnerAnswer = Annotated[str, Field(max_length=MAX_LEARNER_ANSWER)]
Gap = Annotated[str, Field(min_length=1, max_length=MAX_GAP)]
Gaps = Annotated[list[Gap], Field(max_length=MAX_GAPS)]
RecallText = Annotated[str, Field(max_length=MAX_RECALL_TEXT)]
QuizLimit = Annotated[int, Field(ge=1, le=QUIZ_LIMIT_MAX)]


def _one_target_error(value: object, handler: ValidatorFunctionWrapHandler) -> object:
    """Report a bad quiz target once, at `target`, not once per union branch."""
    try:
        return handler(value)
    except ValidationError:
        raise PydanticCustomError(
            "quiz_target", 'target must be a concept id or "due"'
        ) from None


QuizTarget = Annotated[ConceptId | Literal["due"], WrapValidator(_one_target_error)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoteIn(_Input):
    """A note to store: the learner's own words, or a version Claude wrote."""

    text: NoteText
    author: Author
    sources: Sources
    verified: bool = Field(
        default=False,
        description="True when the sources were checked against the text.",
    )


class QuizQuestionIn(_Input):
    """A quiz question. When `choices` is given, it must include the answer."""

    question: Annotated[str, Field(min_length=1, max_length=MAX_QUESTION)]
    answer: Annotated[str, Field(min_length=1, max_length=MAX_ANSWER)]
    choices: (
        Annotated[list[Choice], Field(min_length=MIN_CHOICES, max_length=MAX_CHOICES)]
        | None
    ) = None


QuizQuestions = Annotated[list[QuizQuestionIn], Field(max_length=MAX_QUIZ_QUESTIONS)]

# --- Output models ----------------------------------------------------------


class SubjectInfo(BaseModel):
    """The active study subject, so Claude can judge whether a topic fits."""

    id: str
    name: str
    description: str
    categories: list[str]


class Note(BaseModel):
    id: int
    text: str
    author: Author
    sources: list[str]
    verified: bool
    created_at: datetime


class Concept(BaseModel):
    id: int
    subject: str
    title: str
    category: str
    aliases: list[str]
    notes: list[Note] = Field(description="Every note, oldest first.")
    sources: list[str] = Field(description="All notes' sources, without duplicates.")
    score: float | None = Field(description="Mastery from 0 to 1; null without a quiz.")
    has_quiz: bool
    verified: bool = Field(description="True only when every note is verified.")
    created_at: datetime
    updated_at: datetime


class Progress(BaseModel):
    quiz_attempts: int
    best_score: float | None
    due_for_review: bool
    next_review_at: datetime | None
    last_attempt_at: datetime | None
    recall_count: int
    last_recalled_at: datetime | None
    last_recall_grade: Grade | None


class Related(BaseModel):
    id: int
    title: str
    link: LinkKind


class Candidate(BaseModel):
    id: int
    title: str
    category: str


class NextStep(BaseModel):
    action: Action
    instructions: str


# --- Results per tool -------------------------------------------------------


class SearchResult(BaseModel):
    status: Status
    subject: SubjectInfo
    concept: Concept | None
    progress: Progress | None
    candidates: list[Candidate]
    related: list[Related]
    next_step: NextStep


class SaveConceptResult(BaseModel):
    status: Literal["saved"]
    concept: Concept


class AddNoteResult(BaseModel):
    status: Literal["updated"]
    concept: Concept


class QuizQuestion(BaseModel):
    id: int
    note_id: int | None
    question: str
    choices: list[str] | None
    answer: str
    box: int
    next_review_at: datetime
    due: bool


class QuizConcept(BaseModel):
    id: int
    title: str
    has_quiz: bool
    questions: list[QuizQuestion]


class GetQuizResult(BaseModel):
    mode: Literal["concept", "due"]
    concepts: list[QuizConcept]
    remaining_due: int
    next_due_at: datetime | None


class ReviewNote(BaseModel):
    id: int
    text: str
    sources: list[str]


class SubmitQuizResult(BaseModel):
    status: Literal["recorded"]
    question_id: int
    box: int
    next_review_at: datetime
    score: float | None
    best_score: float | None
    progress: Progress
    review_note: ReviewNote | None


class RecordRecallResult(BaseModel):
    status: Literal["recorded"]
    concept_id: int
    progress: Progress
