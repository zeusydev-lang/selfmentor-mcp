"""Name handling: how titles, aliases and queries are compared."""

import re

# Small words that acronyms usually skip: "Mixture of Experts" is MoE or ME.
SMALL_WORDS = frozenset(
    {"a", "an", "and", "for", "in", "of", "on", "or", "the", "to", "with"}
)

_WORD_SPLIT = re.compile(r"[\s\-]+")
_NOT_WORD = re.compile(r"[^\w]")


def normalize(text: str) -> str:
    """The form names are compared in: case-folded, trimmed, single-spaced."""
    return " ".join(text.split()).casefold()


def _words(name: str) -> list[str]:
    """Normalized words, split on spaces and hyphens, with punctuation removed."""
    words = (_NOT_WORD.sub("", word) for word in _WORD_SPLIT.split(normalize(name)))
    return [word for word in words if word]


def initials(name: str) -> set[str]:
    """Acronym forms of a name of two or more words; empty for a single word.

    Two forms: the first letter of every word, and of every word except small
    words. "Retrieval-Augmented Generation" gives {"rag"}; "Mixture of Experts"
    gives {"moe", "me"}. Forms shorter than two letters are left out.
    """
    words = _words(name)
    if len(words) < 2:
        return set()
    forms = {
        "".join(word[0] for word in words),
        "".join(word[0] for word in words if word not in SMALL_WORDS),
    }
    return {form for form in forms if len(form) >= 2}
