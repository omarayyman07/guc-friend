import re

from ..knowledge.authority import higher_authority

_NUMBER_RE = re.compile(r"\b\d[\d,.]*%?\b")
_MEANINGFUL_WORD_RE = re.compile(r"[a-zA-Z]{4,}")

# Chunks that barely scored at all are noise, not evidence -- drop
# them even if they technically made the top_k cut.
MIN_EVIDENCE_SCORE = 0.05

# How much vocabulary two chunks need to share before we even consider
# whether they might be describing the same specific fact.
CONFLICT_OVERLAP_THRESHOLD = 0.35


def _meaningful_words(text: str) -> set[str]:
    return {word.lower() for word in _MEANINGFUL_WORD_RE.findall(text)}


def _numbers(text: str) -> set[str]:
    return set(_NUMBER_RE.findall(text))


def _looks_conflicting(a: dict, b: dict) -> bool:

    words_a = _meaningful_words(a["text"])
    words_b = _meaningful_words(b["text"])

    if not words_a or not words_b:
        return False

    overlap = len(words_a & words_b) / min(len(words_a), len(words_b))

    if overlap < CONFLICT_OVERLAP_THRESHOLD:
        return False

    numbers_a = _numbers(a["text"])
    numbers_b = _numbers(b["text"])

    # Both mention numbers, on an overlapping topic, but not the same
    # numbers -- plausibly conflicting facts (a deadline, a fee, a
    # percentage, ...). Heuristic, not a semantic conflict model.
    return bool((numbers_a - numbers_b) and (numbers_b - numbers_a) and numbers_a and numbers_b)


def _resolve_pair(a: dict, b: dict) -> tuple[str, str]:
    """
    Decides a winner for one detected conflict using supersession first
    (a document known to be an older version of another loses outright),
    then source authority, matching the brief's "prefer the correct
    source when determinable, otherwise report the conflict honestly."
    Both fields are optional on a document dict -- documents without
    them (the common case before Phase 8 metadata exists, or in any
    test fixture that doesn't set them) always tie, which is exactly
    the pre-Phase-8 "keep both, just annotate" behavior.
    """

    a_superseded = bool(a.get("superseded"))
    b_superseded = bool(b.get("superseded"))

    if a_superseded and not b_superseded:
        return "b", "the other source is a newer version of this document"

    if b_superseded and not a_superseded:
        return "a", "the other source is a newer version of this document"

    winner = higher_authority(a.get("document_type"), b.get("document_type"))

    if winner == "a":
        return "a", "this source has higher authority"

    if winner == "b":
        return "b", "this source has higher authority"

    return "unresolved", "authority and version are tied; could not be resolved automatically"


def resolve_conflicts(evidence: list[dict]) -> list[dict]:
    """
    Detects and resolves conflicts across an evidence set. Each entry
    carries the same document/page identifiers as before Phase 8, plus
    `resolution` ("a"|"b"|"unresolved") and `reason` -- additive fields,
    so any caller only checking `len(conflicts)` or scanning for a
    document/page pair is unaffected.
    """

    conflicts = []

    for i in range(len(evidence)):
        for j in range(i + 1, len(evidence)):

            a, b = evidence[i], evidence[j]

            if a["document"] == b["document"] and a["page"] == b["page"]:
                continue

            if not _looks_conflicting(a, b):
                continue

            resolution, reason = _resolve_pair(a, b)

            conflicts.append(
                {
                    "document_a": a["document"],
                    "page_a": a["page"],
                    "document_b": b["document"],
                    "page_b": b["page"],
                    "resolution": resolution,
                    "reason": reason,
                }
            )

    return conflicts


def build_context(documents: list[dict]) -> dict:
    """
    Turns reranked chunks into structured evidence instead of a flat
    text dump: drops near-zero-score noise, and detects+resolves
    conflicting evidence (differing numbers on an overlapping topic) via
    resolve_conflicts() -- authority/supersession-aware, not just a
    heuristic flag. A resolved conflict's losing side is excluded from
    `resolved_evidence`/`context_text` (and therefore from what
    generation, verification, and citations see); an unresolved one
    keeps both sides and the same "NOTE: conflicting evidence" guidance
    this project has always used.
    """

    evidence = [
        document
        for document in documents
        if document.get("rerank_score", 1.0) >= MIN_EVIDENCE_SCORE
    ]

    if not evidence:
        # Thresholding should never leave the LLM with zero evidence
        # when the reranker did return something.
        evidence = documents

    conflicts = resolve_conflicts(evidence)

    suppressed_keys = set()

    for conflict in conflicts:

        if conflict["resolution"] == "unresolved":
            continue

        loser = "b" if conflict["resolution"] == "a" else "a"
        suppressed_keys.add((conflict[f"document_{loser}"], conflict[f"page_{loser}"]))

    resolved_evidence = [
        document
        for document in evidence
        if (document["document"], document["page"]) not in suppressed_keys
    ]

    if not resolved_evidence:
        # Suppression should never leave zero evidence either.
        resolved_evidence = evidence

    parts = []

    for index, document in enumerate(resolved_evidence, start=1):
        parts.append(
            f"Evidence {index}:\n"
            f"  document: {document['document']}\n"
            f"  page: {document['page']}\n"
            f"  relevance: {round(document.get('rerank_score', 0.0), 3)}\n"
            f"  content: {document['text']}"
        )

    context_text = "\n\n".join(parts)

    unresolved_conflicts = [conflict for conflict in conflicts if conflict["resolution"] == "unresolved"]

    if unresolved_conflicts:
        context_text += (
            "\n\nNOTE: some of the evidence above may conflict with "
            "other evidence (different sources give different specific "
            "values on what looks like the same topic). Follow the "
            "grounding rule about conflicting information."
        )

    return {
        "context_text": context_text,
        "evidence": evidence,
        "resolved_evidence": resolved_evidence,
        "conflicts": conflicts,
    }
