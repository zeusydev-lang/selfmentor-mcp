"""The concept store: validating and writing concepts, and reading one back in full.

Writes check, in order: the pure rules in `validate_write()`, then inside one
transaction the category, name clashes, related links, and the inserts. Every
write stores all it was given or nothing.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, get_args

import psycopg
from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from selfmentor_mcp import quiz, search
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import (
    Author,
    Candidate,
    Concept,
    Note,
    NoteIn,
    Progress,
    QuizQuestionIn,
    Related,
)
from selfmentor_mcp.names import initials, normalize
from selfmentor_mcp.subjects import Subject

AUTHORS = get_args(Author)
MAX_RELATED_SHOWN = 5
NAME_CONSTRAINT = "concept_names_subject_name_norm_key"


# --- Validation -------------------------------------------------------------


@dataclass(frozen=True)
class Named:
    """A value from the call, with the field path to name if it's rejected."""

    value: Any
    field: str


@dataclass(frozen=True)
class NoteDraft:
    text: str
    author: str
    sources: list[str]
    verified: bool


@dataclass(frozen=True)
class QuestionDraft:
    question: str
    answer: str
    choices: list[str] | None


@dataclass(frozen=True)
class Write:
    """A write that passed `validate_write()`: names trimmed, blank sources dropped,
    repeated aliases and links removed."""

    title: str | None
    category: str | None
    note: NoteDraft | None
    aliases: list[Named]
    related: list[Named]
    quiz_questions: list[QuestionDraft]


def _invalid(field: str | None, message: str) -> SelfMentorError:
    return SelfMentorError("invalid_input", message, field=field)


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def validate_write(
    *,
    new: bool,
    title: str | None = None,
    category: str | None = None,
    text: str | None = None,
    author: str | None = None,
    sources: Sequence[str] | None = None,
    verified: bool = False,
    aliases: Sequence[str] | None = None,
    related: Sequence[int | str] | None = None,
    quiz_questions: Sequence[QuizQuestionIn] | None = None,
    note_field: str = "",
) -> Write:
    """Check the rules that need no database, for `save_concept` (`new`) or `add_note`.

    `note_field` prefixes the note's field names: "note." for save_concept, whose
    note is one argument, and "" for add_note, whose note fields are top-level.
    """
    if new:
        if _blank(title):
            raise _invalid("title", "title is blank. Give the concept a name.")
        if _blank(category):
            raise _invalid("category", "category is blank. Pick one of the subject's.")
        if text is None:
            raise _invalid("note", "A new concept needs its first note.")

    note = _validate_note(text, author, sources, verified, note_field)

    names_seen = {normalize(title)} if title else set()
    clean_aliases: list[Named] = []
    for i, alias in enumerate(aliases or []):
        if _blank(alias):
            raise _invalid(f"aliases.{i}", "An alias is blank.")
        norm = normalize(alias)
        if norm not in names_seen:
            names_seen.add(norm)
            clean_aliases.append(Named(alias.strip(), f"aliases.{i}"))

    refs_seen: set[int | str] = set()
    clean_related: list[Named] = []
    for i, ref in enumerate(related or []):
        if isinstance(ref, str):
            if _blank(ref):
                raise _invalid(f"related.{i}", "A related entry is blank.")
            key: int | str = normalize(ref)
            ref = ref.strip()
        else:
            key = ref
        if key not in refs_seen:
            refs_seen.add(key)
            clean_related.append(Named(ref, f"related.{i}"))

    questions = [_validate_question(q, i) for i, q in enumerate(quiz_questions or [])]

    if not new and note is None and not (aliases or related or quiz_questions):
        raise _invalid(
            None,
            "Nothing to add: give at least one of text, aliases, related or "
            "quiz_questions.",
        )

    return Write(
        title=title.strip() if title else None,
        category=normalize(category) if category else None,
        note=note,
        aliases=clean_aliases,
        related=clean_related,
        quiz_questions=questions,
    )


def _validate_note(
    text: str | None,
    author: str | None,
    sources: Sequence[str] | None,
    verified: bool,
    prefix: str,
) -> NoteDraft | None:
    if text is None:
        for name, given in (
            ("author", author),
            ("sources", sources),
            ("verified", verified),
        ):
            if given:
                raise _invalid(f"{prefix}{name}", f"{name} only goes with note text.")
        return None
    if _blank(text):
        raise _invalid(f"{prefix}text", "The note text is blank.")
    if author is None:
        raise _invalid(
            f"{prefix}author", "author is required with a note: learner or claude."
        )
    if author not in AUTHORS:
        raise _invalid(f"{prefix}author", "author must be learner or claude.")
    clean_sources = list(dict.fromkeys(s.strip() for s in sources or [] if s.strip()))
    if not clean_sources:
        raise SelfMentorError(
            "missing_sources",
            "Every note needs at least one source, such as a paper, book, course or "
            "URL. Nothing was saved.",
            field=f"{prefix}sources",
        )
    return NoteDraft(text, author, clean_sources, verified)


def _validate_question(q: QuizQuestionIn, i: int) -> QuestionDraft:
    field = f"quiz_questions.{i}"
    if _blank(q.question):
        raise _invalid(f"{field}.question", f"Question {i} is blank.")
    if _blank(q.answer):
        raise _invalid(f"{field}.answer", f"Question {i} has a blank answer.")
    choices = None
    if q.choices is not None:
        for j, choice in enumerate(q.choices):
            if _blank(choice):
                raise _invalid(
                    f"{field}.choices.{j}", f"Question {i} has a blank choice."
                )
        choices = [c.strip() for c in q.choices]
        if normalize(q.answer) not in {normalize(c) for c in choices}:
            raise _invalid(
                f"{field}.choices",
                f"Question {i}: the answer must be one of its choices.",
            )
    return QuestionDraft(q.question.strip(), q.answer.strip(), choices)


# --- Reading a concept --------------------------------------------------------


@dataclass(frozen=True)
class ConceptView:
    """A concept with the learner's progress on it and its related concepts."""

    concept: Concept
    progress: Progress
    related: list[Related]


def concept_not_found(concept_id: int) -> SelfMentorError:
    return SelfMentorError(
        "concept_not_found",
        f"No concept has id {concept_id}. Search for it with search_knowledge.",
        field="concept_id",
    )


def _score(value: Any) -> float | None:
    return None if value is None else float(value)


def load_concept(
    conn: psycopg.Connection, concept_id: int, now: datetime
) -> ConceptView:
    """The full concept, its progress at `now`, and up to 5 related concepts."""
    cur = conn.cursor(row_factory=dict_row)
    row = cur.execute("SELECT * FROM concepts WHERE id = %s", (concept_id,)).fetchone()
    if row is None:
        raise concept_not_found(concept_id)

    aliases = [
        r["name"]
        for r in cur.execute(
            "SELECT name FROM concept_names WHERE concept_id = %s AND NOT is_title"
            " ORDER BY id",
            (concept_id,),
        )
    ]
    notes = [
        Note(**r)
        for r in cur.execute(
            """
            SELECT n.id, n.text, n.author, n.verified, n.created_at,
                   coalesce(array_agg(s.text ORDER BY s.position)
                            FILTER (WHERE s.text IS NOT NULL), '{}') AS sources
            FROM notes n LEFT JOIN note_sources s ON s.note_id = n.id
            WHERE n.concept_id = %s
            GROUP BY n.id ORDER BY n.id
            """,
            (concept_id,),
        )
    ]
    combined: dict[str, str] = {}
    for note in notes:
        for source in note.sources:
            combined.setdefault(normalize(source), source)

    quiz = cur.execute(
        """
        SELECT count(*) AS questions,
               coalesce(bool_or(q.next_review_at <= %s), false) AS due,
               min(q.next_review_at) AS next_review_at,
               (SELECT count(*) FROM quiz_attempts a JOIN quiz_questions q2
                  ON q2.id = a.question_id WHERE q2.concept_id = %s) AS attempts,
               (SELECT max(a.attempted_at) FROM quiz_attempts a JOIN quiz_questions q2
                  ON q2.id = a.question_id WHERE q2.concept_id = %s) AS last_attempt_at
        FROM quiz_questions q WHERE q.concept_id = %s
        """,
        (now, concept_id, concept_id, concept_id),
    ).fetchone()
    recall = cur.execute(
        """
        SELECT count(*) AS n, max(recalled_at) AS last_at,
               (SELECT grade FROM recalls WHERE concept_id = %s
                ORDER BY recalled_at DESC, id DESC LIMIT 1) AS last_grade
        FROM recalls WHERE concept_id = %s
        """,
        (concept_id, concept_id),
    ).fetchone()
    assert quiz is not None and recall is not None

    related = [
        Related(**r)
        for r in cur.execute(
            """
            WITH explicit AS (
                SELECT c.id, c.title, c.updated_at
                FROM concept_links l
                JOIN concepts c
                  ON c.id = CASE WHEN l.a_id = %(id)s THEN l.b_id ELSE l.a_id END
                WHERE %(id)s IN (l.a_id, l.b_id)
            )
            SELECT id, title, link FROM (
                SELECT id, title, updated_at, 'explicit'::text AS link, 0 AS rank
                FROM explicit
                UNION ALL
                SELECT id, title, updated_at, 'category'::text, 1
                FROM concepts
                WHERE subject = %(subject)s AND category = %(category)s
                  AND id <> %(id)s AND id NOT IN (SELECT id FROM explicit)
            ) r
            ORDER BY rank, updated_at DESC, id DESC
            LIMIT %(limit)s
            """,
            {
                "id": concept_id,
                "subject": row["subject"],
                "category": row["category"],
                "limit": MAX_RELATED_SHOWN,
            },
        )
    ]

    concept = Concept(
        id=row["id"],
        subject=row["subject"],
        title=row["title"],
        category=row["category"],
        aliases=aliases,
        notes=notes,
        sources=list(combined.values()),
        score=_score(row["score"]),
        has_quiz=quiz["questions"] > 0,
        verified=bool(notes) and all(note.verified for note in notes),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
    progress = Progress(
        quiz_attempts=quiz["attempts"],
        best_score=_score(row["best_score"]),
        due_for_review=quiz["due"],
        next_review_at=quiz["next_review_at"],
        last_attempt_at=quiz["last_attempt_at"],
        recall_count=recall["n"],
        last_recalled_at=recall["last_at"],
        last_recall_grade=recall["last_grade"],
    )
    return ConceptView(concept, progress, related)


# --- Writing ----------------------------------------------------------------


@contextmanager
def transaction(conn: psycopg.Connection) -> Iterator[None]:
    """One transaction for a write; database failures become structured errors."""
    try:
        with conn.transaction():
            yield
    except pg_errors.UniqueViolation as error:
        if error.diag.constraint_name != NAME_CONSTRAINT:
            raise
        raise SelfMentorError(
            "duplicate_concept",
            "That title or alias was just saved for another concept. Search for it "
            "and use add_note instead. Nothing was saved.",
        ) from None
    except psycopg.OperationalError:
        raise SelfMentorError(
            "storage_unavailable",
            "Lost the connection to the database. Nothing was saved.",
        ) from None


def _out_of_scope(category: str, subject: Subject) -> SelfMentorError:
    return SelfMentorError(
        "out_of_scope",
        f'"{category}" isn\'t a category of {subject.name}. Use one of: '
        f"{', '.join(subject.categories)}.",
        field="category",
        details={"subject": subject.id, "categories": list(subject.categories)},
    )


def _check_clashes(
    conn: psycopg.Connection,
    subject_id: str,
    names: list[Named],
    own_id: int | None,
) -> None:
    """`duplicate_concept` if any name is another concept's title or alias."""
    if not names:
        return
    taken = {
        norm: (cid, title)
        for norm, cid, title in conn.execute(
            """
            SELECT n.name_norm, c.id, c.title
            FROM concept_names n JOIN concepts c ON c.id = n.concept_id
            WHERE n.subject = %s AND n.name_norm = ANY(%s)
              AND n.concept_id IS DISTINCT FROM %s
            """,
            (subject_id, [normalize(n.value) for n in names], own_id),
        )
    }
    for name in names:
        hit = taken.get(normalize(name.value))
        if hit:
            cid, title = hit
            raise SelfMentorError(
                "duplicate_concept",
                f'"{name.value}" is already saved as concept {cid}, "{title}". '
                f"Use add_note with concept_id {cid} to add to it. Nothing was saved.",
                field=name.field,
                details={"concept_id": cid, "title": title},
            )


def _resolve_related(
    conn: psycopg.Connection,
    subject_id: str,
    refs: list[Named],
    own_id: int | None,
    own_names: set[str],
) -> list[int]:
    """The ids of the related concepts, or `invalid_input` naming the bad entry."""
    ids: list[int] = []
    for ref in refs:
        if isinstance(ref.value, int):
            if ref.value == own_id:
                raise _invalid(
                    ref.field, f"related: {ref.value} is this concept itself."
                )
            found = conn.execute(
                "SELECT id FROM concepts WHERE id = %s AND subject = %s",
                (ref.value, subject_id),
            ).fetchone()
        else:
            if normalize(ref.value) in own_names:
                raise _invalid(
                    ref.field, f'related: "{ref.value}" is this concept itself.'
                )
            found = conn.execute(
                "SELECT concept_id FROM concept_names"
                " WHERE subject = %s AND name_norm = %s",
                (subject_id, normalize(ref.value)),
            ).fetchone()
        if found is None:
            raise _invalid(
                ref.field,
                f'related: no concept "{ref.value}" in this subject. Save it first, '
                "or leave it out.",
            )
        if found[0] == own_id:
            raise _invalid(ref.field, f'related: "{ref.value}" is this concept itself.')
        if found[0] not in ids:
            ids.append(found[0])
    return ids


def _insert_names(
    conn: psycopg.Connection,
    concept_id: int,
    subject_id: str,
    names: list[str],
    is_title: bool = False,
) -> None:
    for name in names:
        conn.execute(
            "INSERT INTO concept_names (concept_id, subject, name, name_norm, is_title)"
            " VALUES (%s, %s, %s, %s, %s)",
            (concept_id, subject_id, name, normalize(name), is_title),
        )


def _rebuild_initials(conn: psycopg.Connection, concept_id: int) -> None:
    """Derive the acronyms of every title and alias the concept has."""
    names = [
        name
        for (name,) in conn.execute(
            "SELECT name FROM concept_names WHERE concept_id = %s", (concept_id,)
        )
    ]
    forms = sorted({form for name in names for form in initials(name)})
    for form in forms:
        conn.execute(
            "INSERT INTO concept_initials (concept_id, initials) VALUES (%s, %s)"
            " ON CONFLICT DO NOTHING",
            (concept_id, form),
        )


def _insert_note(
    conn: psycopg.Connection, concept_id: int, note: NoteDraft, now: datetime
) -> int:
    row = conn.execute(
        "INSERT INTO notes (concept_id, author, text, verified, created_at)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (concept_id, note.author, note.text, note.verified, now),
    ).fetchone()
    assert row is not None
    note_id: int = row[0]
    for position, source in enumerate(note.sources):
        conn.execute(
            "INSERT INTO note_sources (note_id, position, text) VALUES (%s, %s, %s)",
            (note_id, position, source),
        )
    return note_id


def _insert_links(conn: psycopg.Connection, concept_id: int, others: list[int]) -> None:
    for other in others:
        conn.execute(
            "INSERT INTO concept_links (a_id, b_id) VALUES (%s, %s)"
            " ON CONFLICT DO NOTHING",
            (min(concept_id, other), max(concept_id, other)),
        )


def _insert_questions(
    conn: psycopg.Connection,
    concept_id: int,
    note_id: int | None,
    questions: list[QuestionDraft],
    now: datetime,
) -> None:
    """New questions start in box 1 and are due at once."""
    row = conn.execute(
        "SELECT coalesce(max(position) + 1, 0) FROM quiz_questions"
        " WHERE concept_id = %s",
        (concept_id,),
    ).fetchone()
    assert row is not None
    start: int = row[0]
    for offset, q in enumerate(questions):
        conn.execute(
            "INSERT INTO quiz_questions (concept_id, note_id, position, question,"
            " answer, choices, box, next_review_at, created_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)",
            (
                concept_id,
                note_id,
                start + offset,
                q.question,
                q.answer,
                None if q.choices is None else Jsonb(q.choices),
                now,
                now,
            ),
        )


def refresh_score(conn: psycopg.Connection, concept_id: int) -> None:
    """Set score from the question boxes (`quiz.mastery`), and keep the best.

    With no questions, score stays null. GREATEST ignores nulls, so the first
    questions take best_score from null to the new score.
    """
    boxes = [
        box
        for (box,) in conn.execute(
            "SELECT box FROM quiz_questions WHERE concept_id = %s", (concept_id,)
        )
    ]
    score = quiz.mastery(boxes)
    conn.execute(
        """
        UPDATE concepts
        SET score = %(score)s,
            best_score = CASE WHEN %(score)s::numeric IS NULL THEN best_score
                              ELSE GREATEST(best_score, %(score)s::numeric) END
        WHERE id = %(id)s
        """,
        {"score": score, "id": concept_id},
    )


def _guard_near_duplicates(
    conn: psycopg.Connection, subject_id: str, names: list[Named]
) -> None:
    """`possible_duplicate` if the new title or any alias is close to a saved concept.

    Uses the same `search.candidates()` as search_knowledge, on each name, and
    keeps the best-ranked distinct concepts, up to 5.
    """
    found: dict[int, Candidate] = {}
    for name in names:
        for candidate in search.candidates(conn, subject_id, name.value):
            found.setdefault(candidate.id, candidate)
    if not found:
        return
    listed = list(found.values())[: search.MAX_CANDIDATES]
    titles = "; ".join(f'"{c.title}" (concept {c.id})' for c in listed)
    raise SelfMentorError(
        "possible_duplicate",
        f"This may already be saved: {titles}. Ask the learner whether it is one of "
        "these; if so, use add_note on it. If it is a different concept, call "
        "save_concept again with confirm_new true. Nothing was saved.",
        details={"candidates": [c.model_dump() for c in listed]},
    )


def save_concept(
    conn: psycopg.Connection,
    subject: Subject,
    *,
    title: str,
    category: str,
    note: NoteIn,
    aliases: Sequence[str] | None = None,
    related: Sequence[int | str] | None = None,
    quiz_questions: Sequence[QuizQuestionIn] | None = None,
    confirm_new: bool = False,
    now: datetime,
) -> ConceptView:
    """Create a concept in `subject` with its first note. All or nothing."""
    write = validate_write(
        new=True,
        title=title,
        category=category,
        text=note.text,
        author=note.author,
        sources=note.sources,
        verified=note.verified,
        aliases=aliases,
        related=related,
        quiz_questions=quiz_questions,
        note_field="note.",
    )
    assert write.title is not None and write.category is not None
    assert write.note is not None
    if write.category not in subject.categories:
        raise _out_of_scope(write.category, subject)

    with transaction(conn):
        names = [Named(write.title, "title"), *write.aliases]
        _check_clashes(conn, subject.id, names, own_id=None)
        if not confirm_new:
            _guard_near_duplicates(conn, subject.id, names)
        own_names = {normalize(n.value) for n in names}
        links = _resolve_related(conn, subject.id, write.related, None, own_names)

        row = conn.execute(
            "INSERT INTO concepts (subject, title, category, created_at, updated_at)"
            " VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (subject.id, write.title, write.category, now, now),
        ).fetchone()
        assert row is not None
        concept_id: int = row[0]
        _insert_names(conn, concept_id, subject.id, [write.title], is_title=True)
        _insert_names(conn, concept_id, subject.id, [a.value for a in write.aliases])
        _rebuild_initials(conn, concept_id)
        note_id = _insert_note(conn, concept_id, write.note, now)
        _insert_links(conn, concept_id, links)
        if write.quiz_questions:
            _insert_questions(conn, concept_id, note_id, write.quiz_questions, now)
            refresh_score(conn, concept_id)
        return load_concept(conn, concept_id, now)


def add_note(
    conn: psycopg.Connection,
    subject: Subject,
    concept_id: int,
    *,
    text: str | None = None,
    author: str | None = None,
    sources: Sequence[str] | None = None,
    verified: bool = False,
    aliases: Sequence[str] | None = None,
    related: Sequence[int | str] | None = None,
    quiz_questions: Sequence[QuizQuestionIn] | None = None,
    now: datetime,
) -> ConceptView:
    """Add a note, aliases, links or questions to a saved concept. All or nothing."""
    write = validate_write(
        new=False,
        text=text,
        author=author,
        sources=sources,
        verified=verified,
        aliases=aliases,
        related=related,
        quiz_questions=quiz_questions,
    )

    with transaction(conn):
        found = conn.execute(
            "SELECT id FROM concepts WHERE id = %s AND subject = %s FOR UPDATE",
            (concept_id, subject.id),
        ).fetchone()
        if found is None:
            raise concept_not_found(concept_id)
        own_names = {
            norm
            for (norm,) in conn.execute(
                "SELECT name_norm FROM concept_names WHERE concept_id = %s",
                (concept_id,),
            )
        }
        new_aliases = [a for a in write.aliases if normalize(a.value) not in own_names]
        _check_clashes(conn, subject.id, new_aliases, own_id=concept_id)
        links = _resolve_related(conn, subject.id, write.related, concept_id, own_names)

        if new_aliases:
            _insert_names(conn, concept_id, subject.id, [a.value for a in new_aliases])
            _rebuild_initials(conn, concept_id)
        note_id = (
            _insert_note(conn, concept_id, write.note, now) if write.note else None
        )
        _insert_links(conn, concept_id, links)
        if write.quiz_questions:
            _insert_questions(conn, concept_id, note_id, write.quiz_questions, now)
            refresh_score(conn, concept_id)
        conn.execute(
            "UPDATE concepts SET updated_at = %s WHERE id = %s", (now, concept_id)
        )
        return load_concept(conn, concept_id, now)
