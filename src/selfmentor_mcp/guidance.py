"""The `next_step` that tells Claude what to do with a search result.

Fixed templates, filled in with the query, the concept and the subject. Every
template tells Claude to work from the learner's saved notes, not from its own
knowledge.
"""

from selfmentor_mcp.models import Candidate, NextStep, Status
from selfmentor_mcp.subjects import Subject

NOTES_ONLY = (
    "Summarize only from the learner's saved notes in this result, not from your "
    "own knowledge."
)


def next_step(
    status: Status,
    query: str,
    subject: Subject,
    candidates: list[Candidate],
    title: str | None = None,
    concept_id: int | None = None,
) -> NextStep:
    """The action for a search status, with plain-language instructions."""
    if status == "found":
        return NextStep(
            action="recall_first", instructions=_recall_first(title, concept_id)
        )
    if status == "close":
        return NextStep(
            action="show", instructions=_show_close(query, title, concept_id)
        )
    if status == "several":
        return NextStep(action="show", instructions=_show_several(query, candidates))
    return NextStep(action="save_new", instructions=_save_new(query, subject))


def _recall_first(title: str | None, concept_id: int | None) -> str:
    return (
        f'"{title}" (concept {concept_id}) is in the library. '
        "1. If the learner hasn't recalled it yet, ask them to explain it in their "
        "own words first, before you show anything. "
        f"2. {NOTES_ONLY} "
        "3. Compare that summary with the learner's recall, and point out the gaps "
        "and mistakes. "
        f"4. Call record_recall with concept_id {concept_id}, a grade (missed, "
        "partial or solid) and the gaps you found."
    )


def _show_close(query: str, title: str | None, concept_id: int | None) -> str:
    return (
        f'No exact match for "{query}". The closest saved concept is "{title}" '
        f"(concept {concept_id}). Show it to the learner and ask them to confirm it "
        "is what they meant; don't treat a near match as found until they do. "
        f'If they confirm, offer to add "{query}" as an alias with add_note '
        f"(concept_id {concept_id}) so it matches next time, then continue as for a "
        f"found concept: let them recall it first. {NOTES_ONLY}"
    )


def _show_several(query: str, candidates: list[Candidate]) -> str:
    listed = "; ".join(f'"{c.title}" (concept {c.id})' for c in candidates)
    return (
        f'No exact match for "{query}", but several saved concepts are close: '
        f"{listed}. Show the candidates and ask the learner to confirm which one "
        "they meant; don't treat any of them as found until they do. Then call "
        "search_knowledge with that concept's title and continue from there. "
        f"{NOTES_ONLY}"
    )


def _save_new(query: str, subject: Subject) -> str:
    categories = ", ".join(subject.categories)
    return (
        f'Nothing in the library matches "{query}". '
        f"1. Scope check first: does the topic fit the subject {subject.name} "
        f"({subject.description}) and one of its categories ({categories})? If "
        "not, tell the learner it is out of scope for this library and save nothing. "
        "2. If it fits, ask the learner whether to save their recall as it stands, "
        "or to fill the gaps with sourced material first. "
        "3. Show two versions of the note: the learner's version (author learner) "
        "and a Claude version you write from sources (author claude), and let them "
        "pick. "
        "4. Call save_concept with the chosen note. At least one source is required "
        "to save. Include the acronym and the expanded form as the title and "
        "aliases, and offer a few quiz questions written from the note. "
        "Work from the learner's recall and the sources, not from your own knowledge."
    )
