"""Finding saved concepts: exact names first, then near matches.

Near matches come from three signals, grouped per concept and ranked by the
best one: approximate titles and aliases (pg_trgm), derived initials, and full
text over titles and notes. The near-duplicate guard in `save_concept` uses the
same `candidates()`, so search and save agree on what counts as close.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

from selfmentor_mcp import store
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.models import Candidate, Status
from selfmentor_mcp.names import normalize
from selfmentor_mcp.subjects import Subject

MAX_CANDIDATES = 5

# Thresholds, tuned against the spec's scenarios ("embedings", "RAG", "vector").
NAME_SIMILARITY = 0.3  # similarity(name, query): whole-string trigram overlap
WORD_SIMILARITY = 0.6  # word_similarity(query, name): the query inside a longer name
# Ranks for the other signals. Names score their similarity (0.3 to 1); an
# initials hit ranks near the top; full text ranks below any name match.
INITIALS_SCORE = 0.95
FULL_TEXT_BASE = 0.2
FULL_TEXT_CAP = 0.1

_COMPACT_DROP = re.compile(r"[\s.\-]+")


def compact(text: str) -> str:
    """A query in the form initials are stored in: "R.A.G." and "r a g" give "rag"."""
    return _COMPACT_DROP.sub("", text.casefold())


_CANDIDATES_SQL = """
WITH q AS (
    SELECT %(norm)s::text AS norm, websearch_to_tsquery('english', %(raw)s) AS tsq
),
hits AS (
    SELECT n.concept_id,
           greatest(similarity(n.name_norm, q.norm),
                    word_similarity(q.norm, n.name_norm)) AS score
    FROM concept_names n, q
    WHERE n.subject = %(subject)s
      AND (similarity(n.name_norm, q.norm) >= %(name_sim)s
           OR word_similarity(q.norm, n.name_norm) >= %(word_sim)s)
    UNION ALL
    SELECT i.concept_id, %(initials_score)s
    FROM concept_initials i JOIN concepts c ON c.id = i.concept_id
    WHERE c.subject = %(subject)s AND i.initials = %(compact)s
    UNION ALL
    SELECT n.concept_id, %(fts_base)s + least(ts_rank(n.search_doc, q.tsq), %(fts_cap)s)
    FROM notes n JOIN concepts c ON c.id = n.concept_id, q
    WHERE c.subject = %(subject)s AND n.search_doc @@ q.tsq
    UNION ALL
    SELECT c.id, %(fts_base)s
                 + least(ts_rank(to_tsvector('english', c.title), q.tsq), %(fts_cap)s)
    FROM concepts c, q
    WHERE c.subject = %(subject)s AND to_tsvector('english', c.title) @@ q.tsq
)
SELECT c.id, c.title, c.category
FROM hits h JOIN concepts c ON c.id = h.concept_id
GROUP BY c.id
ORDER BY max(h.score) DESC, c.updated_at DESC, c.id
LIMIT %(limit)s
"""


def candidates(
    conn: psycopg.Connection,
    subject_id: str,
    text: str,
    limit: int = MAX_CANDIDATES,
) -> list[Candidate]:
    """Concepts in the subject that are close to `text`, best first."""
    params = {
        "norm": normalize(text),
        "raw": text,
        "compact": compact(text),
        "subject": subject_id,
        "name_sim": NAME_SIMILARITY,
        "word_sim": WORD_SIMILARITY,
        "initials_score": INITIALS_SCORE,
        "fts_base": FULL_TEXT_BASE,
        "fts_cap": FULL_TEXT_CAP,
        "limit": limit,
    }
    cur = conn.cursor(row_factory=dict_row)
    return [Candidate(**row) for row in cur.execute(_CANDIDATES_SQL, params)]


@dataclass(frozen=True)
class SearchOutcome:
    status: Status
    view: store.ConceptView | None
    candidates: list[Candidate]


def exact_match(conn: psycopg.Connection, subject_id: str, text: str) -> int | None:
    """The concept whose title or alias equals `text` after normalizing, if any."""
    row = conn.execute(
        "SELECT concept_id FROM concept_names WHERE subject = %s AND name_norm = %s",
        (subject_id, normalize(text)),
    ).fetchone()
    return None if row is None else row[0]


def find(
    conn: psycopg.Connection, subject: Subject, query: str, now: datetime
) -> SearchOutcome:
    """Look a query up: found, close, several or not_found."""
    if not query.strip():
        raise SelfMentorError("invalid_input", "query is blank.", field="query")
    concept_id = exact_match(conn, subject.id, query)
    if concept_id is not None:
        view = store.load_concept(conn, concept_id, now)
        return SearchOutcome("found", view, [])
    near = candidates(conn, subject.id, query)
    if not near:
        return SearchOutcome("not_found", None, [])
    if len(near) == 1:
        return SearchOutcome("close", store.load_concept(conn, near[0].id, now), near)
    return SearchOutcome("several", None, near)
