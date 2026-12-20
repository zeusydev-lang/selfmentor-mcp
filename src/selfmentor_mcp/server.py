"""The selfmentor MCP server: a personal library of AI engineering concepts.

Run it over stdio:
  uv run selfmentor-mcp

The server never calls an LLM. The calling Claude summarizes notes, drafts note
versions, writes and grades quiz questions, and judges whether a topic is in
scope; the server stores data, enforces the rules and schedules reviews.

Every failure the caller can act on comes back as an error result whose text is
a JSON object: {"code": ..., "message": ..., "field": ..., "details": ...}.
"""

import functools
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, cast

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, TextContent
from pydantic import Field, ValidationError

from selfmentor_mcp import db, quiz, recall, search, store
from selfmentor_mcp.errors import SelfMentorError, invalid_input
from selfmentor_mcp.guidance import next_step
from selfmentor_mcp.models import (
    QUIZ_LIMIT_DEFAULT,
    AddNoteResult,
    Aliases,
    Author,
    Category,
    ConceptId,
    Gaps,
    GetQuizResult,
    Grade,
    LearnerAnswer,
    Name,
    NoteIn,
    NoteText,
    Query,
    QuestionId,
    QuizLimit,
    QuizQuestions,
    QuizTarget,
    RecallText,
    RecordRecallResult,
    RelatedRefs,
    SaveConceptResult,
    SearchResult,
    Sources,
    SubjectInfo,
    SubmitQuizResult,
)
from selfmentor_mcp.subjects import Subject, active_subject

INSTRUCTIONS = (
    "A personal library of AI engineering concepts, written in the learner's own "
    "notes. The notes are the source of truth: summarize from them, not from your "
    "own knowledge. Let the learner try to recall a topic before you show what's "
    "saved. Every tool returns JSON; errors are JSON objects with a `code`."
)


def error_result(error: SelfMentorError) -> CallToolResult:
    """An MCP error result whose only content is the error's JSON."""
    text = json.dumps(error.to_dict())
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)


class SelfMentorServer(MCPServer):
    """MCPServer that reports rejected tool arguments as `invalid_input` JSON.

    The SDK validates arguments against the input schema before a tool runs and
    reports failures as plain text. This keeps them in the same JSON shape as
    every other error.
    """

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Any = None
    ) -> Any:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            cause = exc.__cause__
            if not isinstance(exc, UnexpectedToolError) and isinstance(
                cause, ValidationError
            ):
                return error_result(invalid_input(cause))
            raise


def tool_errors[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    """Return a SelfMentorError (or a validation error in the body) as a JSON error.

    The wrapper keeps the tool's signature and return annotation, so its input
    and output schemas are unchanged; the SDK passes a CallToolResult through.
    """

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except SelfMentorError as error:
            return cast(R, error_result(error))
        except ValidationError as error:
            return cast(R, error_result(invalid_input(error)))

    return wrapper


def clock() -> datetime:
    """The current time in UTC. Tests replace it with a fixed clock."""
    return datetime.now(UTC)


server = SelfMentorServer(name="selfmentor", instructions=INSTRUCTIONS)


def subject_info(subject: Subject) -> SubjectInfo:
    return SubjectInfo(
        id=subject.id,
        name=subject.name,
        description=subject.description,
        categories=list(subject.categories),
    )


@server.tool()
@tool_errors
def search_knowledge(
    query: Annotated[
        Query,
        Field(
            description=(
                "What the learner wants to look up: a title, an acronym or a few "
                "words. Ask them to recall the topic before you show the result."
            )
        ),
    ],
) -> SearchResult:
    """Look a topic up in the learner's library of saved concepts.

    Returns found (an exact title or alias), close (one near match), several
    (up to 5 candidates) or not_found, with the subject and a next_step that says
    what to do. When there is a concept, its notes are the source of truth.
    """
    subject = active_subject()
    with db.connect() as conn:
        outcome = search.find(conn, subject, query, clock())
    view = outcome.view
    return SearchResult(
        status=outcome.status,
        subject=subject_info(subject),
        concept=view.concept if view else None,
        progress=view.progress if view else None,
        candidates=outcome.candidates,
        related=view.related if view else [],
        next_step=next_step(
            outcome.status,
            query,
            subject,
            outcome.candidates,
            title=view.concept.title if view else None,
            concept_id=view.concept.id if view else None,
        ),
    )


# --- Parameter docs shared by save_concept and add_note -----------------------

ALIASES_DOC = (
    "Other names for the concept. Include both the acronym and the expanded form, "
    'such as "RAG" for "Retrieval-Augmented Generation".'
)
RELATED_DOC = (
    "Concepts already saved in this subject that this one relates to, by id, "
    "title or alias. Links work both ways."
)
QUIZ_DOC = (
    "Optional quiz questions written from this note. Offer the learner a few; each "
    "needs a question and an answer, and `choices`, if given, must include the "
    "answer. Questions start due at once."
)


@server.tool()
@tool_errors
def save_concept(
    title: Annotated[
        Name,
        Field(
            description="The concept's name, such as 'Retrieval-Augmented Generation'."
        ),
    ],
    category: Annotated[
        Category,
        Field(
            description="One of the subject's categories, such as rag or embeddings."
        ),
    ],
    note: Annotated[
        NoteIn,
        Field(
            description=(
                "The first note. Offer the learner two versions: their own recall "
                "(author learner) and one you write from sources (author claude), and "
                "save the one they pick. At least one source is required."
            )
        ),
    ],
    aliases: Annotated[Aliases | None, Field(description=ALIASES_DOC)] = None,
    related: Annotated[RelatedRefs | None, Field(description=RELATED_DOC)] = None,
    quiz_questions: Annotated[QuizQuestions | None, Field(description=QUIZ_DOC)] = None,
    confirm_new: Annotated[
        bool,
        Field(
            description=(
                "Set true only after a possible_duplicate error, when the learner "
                "confirms this is a different concept from the candidates."
            )
        ),
    ] = False,
) -> SaveConceptResult:
    """Save a new concept in the learner's library, with its first note.

    Use it after search_knowledge returns not_found and the topic fits the subject.
    If it returns duplicate_concept, use add_note on the existing concept instead.
    """
    with db.connect() as conn:
        view = store.save_concept(
            conn,
            active_subject(),
            title=title,
            category=category,
            note=note,
            aliases=aliases,
            related=related,
            quiz_questions=quiz_questions,
            confirm_new=confirm_new,
            now=clock(),
        )
    return SaveConceptResult(status="saved", concept=view.concept)


@server.tool()
@tool_errors
def add_note(
    concept_id: Annotated[ConceptId, Field(description="The id of a saved concept.")],
    text: Annotated[
        NoteText | None,
        Field(
            description=(
                "A new note. As with save_concept, offer the learner's version and "
                "your own version, and save the one they pick."
            )
        ),
    ] = None,
    author: Annotated[
        Author | None,
        Field(description="Who wrote the note: learner or claude. Required with text."),
    ] = None,
    sources: Annotated[
        Sources | None,
        Field(
            description="Where the note comes from. At least one, required with text."
        ),
    ] = None,
    verified: Annotated[
        bool,
        Field(description="True when the sources were checked against the text."),
    ] = False,
    aliases: Annotated[Aliases | None, Field(description=ALIASES_DOC)] = None,
    related: Annotated[RelatedRefs | None, Field(description=RELATED_DOC)] = None,
    quiz_questions: Annotated[
        QuizQuestions | None,
        Field(description=QUIZ_DOC + " Sent with text, they are tied to that note."),
    ] = None,
) -> AddNoteResult:
    """Add to a concept that is already saved: a note, aliases, links or questions.

    Give at least one of text, aliases, related or quiz_questions. Use it when the
    learner adds to a concept, confirms a near match (save their wording as an
    alias), or when save_concept returns duplicate_concept.
    """
    with db.connect() as conn:
        view = store.add_note(
            conn,
            active_subject(),
            concept_id,
            text=text,
            author=author,
            sources=sources,
            verified=verified,
            aliases=aliases,
            related=related,
            quiz_questions=quiz_questions,
            now=clock(),
        )
    return AddNoteResult(status="updated", concept=view.concept)


def main() -> None:
    """Start the server over stdio."""
    server.run("stdio")


if __name__ == "__main__":
    main()


@server.tool()
@tool_errors
def get_quiz(
    target: Annotated[
        QuizTarget,
        Field(
            description=(
                'A concept id for all of that concept\'s questions, or "due" for '
                "the questions due for review across the library."
            )
        ),
    ],
    limit: Annotated[
        QuizLimit,
        Field(description='With "due": how many questions to return, 1 to 20.'),
    ] = QUIZ_LIMIT_DEFAULT,
) -> GetQuizResult:
    """Fetch quiz questions, with their answers, for review.

    The answers are for you to grade with: ask one question at a time and wait
    for the learner's answer before you reveal it. Grade the answer yourself, then
    call submit_quiz_result. With "due", remaining_due says how many are left for
    another round, and next_due_at says when the next review is due.
    """
    subject = active_subject()
    with db.connect() as conn:
        if target == "due":
            return quiz.get_due(conn, subject, clock(), limit)
        return quiz.get_for_concept(conn, subject, target, clock())


@server.tool()
@tool_errors
def submit_quiz_result(
    question_id: Annotated[QuestionId, Field(description="The question's id.")],
    correct: Annotated[bool, Field(description="Your grade of the learner's answer.")],
    learner_answer: Annotated[
        LearnerAnswer | None,
        Field(description="What the learner answered, in their words."),
    ] = None,
) -> SubmitQuizResult:
    """Record the learner's answer to a quiz question and reschedule it.

    A correct answer moves the question up a box (reviewed later); a wrong one
    sends it back to box 1 (reviewed tomorrow). If the result has review_note, tell
    the learner which note to reread and show its text and sources.
    """
    with db.connect() as conn:
        return quiz.submit(
            conn, active_subject(), question_id, correct, learner_answer, clock()
        )


@server.tool()
@tool_errors
def record_recall(
    concept_id: Annotated[ConceptId, Field(description="The concept recalled.")],
    grade: Annotated[
        Grade,
        Field(
            description=(
                "How the recall compared with the saved notes: missed, partial or "
                "solid."
            )
        ),
    ],
    gaps: Annotated[
        Gaps,
        Field(
            description=(
                "What the learner left out or got wrong, one short item each. "
                "Empty when nothing was missed."
            )
        ),
    ],
    recall_text: Annotated[
        RecallText | None,
        Field(description="The learner's recall, in their own words."),
    ] = None,
) -> RecordRecallResult:
    """Log the learner's free recall of a concept, after comparing it with the notes.

    Recalls are history only: they don't change the quiz schedule or the score.
    """
    with db.connect() as conn:
        return recall.record(
            conn, active_subject(), concept_id, grade, gaps, recall_text, clock()
        )
