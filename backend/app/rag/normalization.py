"""
Deterministic query/identifier normalization -- no LLM call, no
guessing. This is what lets "MATH301", "MATH 301", and "Math-301"
compare equal, and what feeds the lexical index's exact-identifier
column (app/knowledge/database.py) and the reranker's metadata-match
term. The original query text is never discarded -- normalize_query()
always returns it alongside the normalized/expanded forms.
"""

import re

from ..config import MAX_QUERY_EXPANSIONS

# Real GUC filenames commonly use underscores as separators
# ("MATH301_Winter2025.pdf"), and underscore counts as a \w character --
# a plain \b boundary silently fails to match right after it. Lookaround
# assertions are used instead of \b so "not preceded/followed by an
# alphanumeric" is checked explicitly, regardless of what separator
# (space, dash, underscore, or nothing) surrounds the code.
COURSE_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,5})[\s\-_]?(\d{3})(?!\d)")
NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")

# Small, bounded, evidence-grounded GUC terminology map. Every entry here
# must be a genuinely common GUC abbreviation, not a guess -- an
# unjustified large synonym dictionary would violate the brief's own
# "prefer a small number of high-value alternatives" instruction.
ABBREVIATION_MAP: dict[str, str] = {
    "guc": "german university in cairo",
}


def normalize_course_code(text: str) -> str | None:
    """Canonical 'CODE NNN' form (e.g. 'MATH 301'), or None if no course-code-shaped substring exists."""

    match = COURSE_CODE_RE.search(text)

    if not match:
        return None

    return f"{match.group(1).upper()} {match.group(2)}"


def normalize_whitespace_case(text: str) -> str:

    return re.sub(r"\s+", " ", text).strip()


def extract_identifiers(text: str) -> list[str]:
    """
    Course codes (compact canonical form, e.g. 'MATH301') and bare
    numbers/percentages -- the exact-match vocabulary indexed alongside
    each chunk's free text (see KnowledgeDatabase.index_chunks()).
    """

    identifiers: set[str] = set()

    for match in COURSE_CODE_RE.finditer(text):
        identifiers.add(f"{match.group(1).upper()}{match.group(2)}")

    for match in NUMBER_RE.finditer(text):
        identifiers.add(match.group(0).rstrip("%"))

    return sorted(identifiers)


_HISTORICAL_MARKERS_RE = re.compile(
    r"\b(19\d{2}|20\d{2})\b|\bused to\b|\bpreviously\b|\bin the past\b|\bold policy\b|\bprior version\b|\bhistorical(ly)?\b",
    re.IGNORECASE,
)


def is_historical_query(query: str) -> bool:
    """
    Deliberately narrow: only an explicit year or an explicit historical
    phrase counts. Plain past-tense wording ("what was the fee") is NOT
    enough -- that would make ordinary questions accidentally prefer
    superseded documents, exactly the failure mode Section 16 warns
    against ("retrieval should prefer applicable/current documents when
    the user asks a present-tense question").
    """

    return bool(_HISTORICAL_MARKERS_RE.search(query))


class NormalizedQuery:

    def __init__(self, original: str, normalized: str, course_code: str | None, expansions: list[str]):
        self.original = original
        self.normalized = normalized
        self.course_code = course_code
        self.expansions = expansions


def normalize_query(query: str, max_expansions: int = MAX_QUERY_EXPANSIONS) -> NormalizedQuery:
    """
    Bounded normalization + expansion: at most `max_expansions` extra
    query variants, never dozens. The original query is always preserved
    on the returned object -- callers decide how to use the variants,
    this function never mutates the question itself.
    """

    normalized = normalize_whitespace_case(query)
    course_code = normalize_course_code(query)

    expansions: list[str] = []

    raw_match = COURSE_CODE_RE.search(normalized)

    if course_code and raw_match and raw_match.group(0) != course_code:
        canonical_form = normalized.replace(raw_match.group(0), course_code)
        expansions.append(canonical_form)

    lowered = normalized.lower()

    for abbreviation, expansion in ABBREVIATION_MAP.items():

        if len(expansions) >= max_expansions:
            break

        if re.search(rf"\b{re.escape(abbreviation)}\b", lowered) and expansion not in lowered:
            expansions.append(re.sub(rf"\b{re.escape(abbreviation)}\b", expansion, normalized, flags=re.IGNORECASE))

    return NormalizedQuery(
        original=query,
        normalized=normalized,
        course_code=course_code,
        expansions=expansions[:max_expansions],
    )
