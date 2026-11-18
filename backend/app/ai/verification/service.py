"""
Deterministic, multi-signal answer verification -- no LLM call. Wraps
and extends verifier.verify()/confidence.evaluate() (both kept
unchanged, both still independently tested) rather than replacing them:
this service calls verify() for the baseline bulk-overlap/refusal
signal -- against a combined RAG+memory text pool, fixing the
memory-blind-spot a bare verify() call has -- and confidence.evaluate()
for the legacy HIGH/MEDIUM/LOW mapping, then layers per-sentence
grounding, numeric-consistency (the hallucination / contradicts-
evidence / calculator-authority mechanism), citation quality, and
answer-relevance checks on top.

VERIFICATION_MODEL is defined in config for a future semantic-judgment
escalation but is not called here -- every check below is deterministic
by design. This session repeatedly hit the Groq daily quota wall, so a
mandatory LLM call on every knowledge-pipeline answer would be a real,
demonstrated cost, not a theoretical one.
"""

import math
import re

import numpy as np

from .models import RecommendedAction, VerificationResult
from ..confidence import evaluate as evaluate_confidence
from ..verifier import _REFUSAL_MARKERS, verify as legacy_verify
from ...config import VERIFICATION_CONFIDENCE_THRESHOLD

_CONTENT_WORD_RE = re.compile(r"[a-zA-Z]{4,}")
# Allows a narrow no-break space (U+202F) or non-breaking space (U+00A0)
# between the digits and a "%" -- Groq's models routinely format
# percentages this way (e.g. "75 %"), which a plain \d+%? pattern
# would silently split into a bare "75" and a stray, unattached "%".
# Found via a real live-test false positive on "What is the minimum
# attendance requirement?", not by inspection.
# The (?:[space]\d{3})* group additionally accepts a space used as a
# thousands separator, which Groq models emit routinely ("1 400 LE").
# Without it that splits into "1" and "400", and the phantom "400" --
# absent from evidence that says "1400" -- was reported as a fabricated
# number, discarding a correct answer. Requiring exactly three trailing
# digits stops "3 working days" from merging into one number.
_NUMBER_RE = re.compile(r"\b\d[\d,]*(?:[   ]\d{3})*\.?\d*[   ]?%?")
_NUMBER_CLEAN_RE = re.compile(r"[\s  ,]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

# How much of an evidence document's own vocabulary needs to be
# reflected in the final answer for that citation to count as "actually
# relevant" -- deliberately lenient (a normal answer often only draws
# on part of what was retrieved; this only catches near-zero usage).
_CITATION_RELEVANCE_FLOOR = 0.2

# A number stated in the answer but absent from the evidence is the
# sharpest hallucination signal available here, so it is always checked.
# It used to be suppressed for sentences whose wording closely matched
# the evidence, which had it backwards: "attendance is not recorded after
# the first 45 minutes" against evidence saying 15 is *maximally*
# dangerous precisely because everything around the wrong number is
# right. Legitimately derived numbers are already protected upstream by
# the percent-complement rule in _number_supported().
_NUMBER_CHECK_OVERLAP_CEILING = 1.01

# Word-overlap is a weak proxy for grounding in both directions: it
# rejects correct paraphrases and accepts fabrications built from
# plausible vocabulary. So a *minority* of low-overlap sentences (a
# lead-in, a closing offer to help, a restatement in the model's own
# words) must not condemn an otherwise grounded answer.
_UNSUPPORTED_CLAIM_TOLERANCE = 0.5

# Evidence is retrieved *for this question*. An answer well grounded in
# that evidence is on-topic by construction, whatever vocabulary it
# happens to share with the question wording -- so relevance only counts
# against an answer that is also poorly grounded.
_RELEVANCE_GROUNDING_RESCUE = 0.5


# Cosine similarity, against the local embedding model, above which a
# sentence counts as grounded even though it shares little vocabulary
# with the evidence. Calibrated on real pairs from this corpus:
# faithful paraphrases scored 0.59-0.73, fabrications about the same
# topic 0.51-0.53, an unrelated claim 0.40. The margin is real but
# narrow -- bge-small is an embedding model, not an entailment model --
# so this is a second chance for paraphrases, not proof of a fact.
_SEMANTIC_SUPPORT_THRESHOLD = 0.55

# Below this many content words a sentence carries too little signal for
# an embedding comparison to mean anything ("Let me know if you need
# more."), so it is neither rescued nor counted against the answer.
_SEMANTIC_MIN_WORDS = 3


def _content_words(text: str) -> set[str]:
    return {word.lower() for word in _CONTENT_WORD_RE.findall(text or "")}


class _SemanticGrounding:
    """
    Second opinion for sentences that fail the word-overlap check.

    Word overlap cannot tell a correct restatement from an unrelated
    claim -- "if you arrive more than a quarter of an hour late your
    presence is not registered" and "attendance is not recorded after
    the first 15 minutes" are the same rule with almost no shared
    vocabulary. Embeddings can. Uses the model the retriever already
    loaded, so this adds no dependency, no network call and no quota
    cost; evidence is embedded lazily and only once per verification.
    """

    # Evidence chunks run to ~1000 characters. Embedding one whole chunk
    # dilutes the one sentence the answer is actually restating, so the
    # comparison is done passage-by-passage instead. Bounded so a large
    # retrieval set can't turn this into an expensive operation.
    #
    # Embedding runs on the CPU and was measured at ~4 s for 150 units
    # -- time the student spends waiting for the reply to "finish". So
    # only the units that share the most words with the answer are
    # embedded: a paraphrase almost always keeps a few content words
    # (course codes, "attendance", "tutorial"...), so this keeps the
    # matches that matter at a fraction of the cost.
    _MAX_UNITS = 16
    _MAX_UNIT_CHARS = 200

    def __init__(self, model, texts: list[str], answer: str = ""):
        self._model = model
        answer_words = _content_words(answer) if answer else set()
        units = []
        for text in texts:
            if not text or not text.strip():
                continue
            for unit in _split_sentences(text):
                # Bullet lists without full stops come back as one huge
                # "sentence"; a batch is padded to its longest member, so
                # one such unit made every embedding call ~1 s. A
                # paraphrase match only needs the local passage.
                unit = unit.strip()[: self._MAX_UNIT_CHARS]
                words = _content_words(unit)
                if len(words) >= _SEMANTIC_MIN_WORDS:
                    units.append((len(words & answer_words), len(units), unit))
        if answer_words:
            units.sort(key=lambda item: (-item[0], item[1]))
        self._texts = [unit for _, _, unit in units[: self._MAX_UNITS]]
        self._vectors = None

    def _evidence_vectors(self):
        """Evidence embeddings as one L2-normalised numpy matrix (rows), so a sentence is checked with a single matrix product."""
        if self._vectors is None:
            try:
                matrix = np.asarray(self._model.embed_documents(self._texts), dtype=np.float32)
                norms = np.linalg.norm(matrix, axis=1, keepdims=True)
                self._vectors = matrix / np.where(norms == 0, 1, norms)
            except Exception:
                self._vectors = np.zeros((0, 0), dtype=np.float32)
        return self._vectors

    def supports(self, sentence: str) -> bool:
        if self._model is None or not self._texts:
            return False

        if len(_content_words(sentence)) < _SEMANTIC_MIN_WORDS:
            return False

        try:
            vectors = self._evidence_vectors()
            if vectors.size == 0:
                return False
            sentence_vector = np.asarray(self._model.embed_query(sentence), dtype=np.float32)
            norm = float(np.linalg.norm(sentence_vector)) or 1.0
            return bool(np.max(vectors @ (sentence_vector / norm)) >= _SEMANTIC_SUPPORT_THRESHOLD)
        except Exception:
            # Verification must never take down /ask (fail-open).
            return False


def _claim_numbers(text: str) -> set[str]:
    """
    Numeric literals worth checking against evidence -- ignores bare
    single digits (list markers, "part 1", etc.) unless they carry a
    percent sign, to avoid false positives on ordinary formatting.
    Normalizes away commas and any whitespace between digits and "%" so
    "1,400" / "75 %" / "75 %" all compare consistently.
    """

    numbers = set()

    for token in _NUMBER_RE.findall(text or ""):

        # A trailing "." is the sentence ending, not a decimal point:
        # "room C7.301." must compare equal to "C7.301" in the answer.
        normalized = _NUMBER_CLEAN_RE.sub("", token).rstrip(".")
        digits = normalized.rstrip("%")

        if not digits:
            continue

        if len(digits.replace(".", "")) >= 2 or normalized.endswith("%"):
            numbers.add(normalized)

    return numbers


def _percent_value(number: str) -> float | None:

    if not number.endswith("%"):
        return None

    try:
        return float(number[:-1])
    except ValueError:
        return None


def _number_supported(number: str, evidence_numbers: set[str], evidence_percents: set[float]) -> bool:
    """
    True if the number appears in evidence verbatim, or -- for a
    percentage -- if its complement-to-100 does. "At least 75% of
    tutorials" is a completely safe, correct restatement of evidence
    that literally says "no more than 25% absence"; a purely textual
    check can't see that 75 = 100 - 25 without this.
    """

    if number in evidence_numbers:
        return True

    value = _percent_value(number)

    if value is None:
        return False

    complement = 100 - value

    return any(abs(complement - evidence_value) < 0.5 for evidence_value in evidence_percents)


def _split_sentences(text: str) -> list[str]:

    text = (text or "").strip()

    if not text:
        return []

    sentences = [sentence.strip() for sentence in _SENTENCE_SPLIT_RE.split(text) if sentence.strip()]

    return sentences or [text]


def _word_matches(a: str, b: str) -> bool:
    """
    Exact match, or one word is a >=4-character prefix of the other --
    a cheap stand-in for stemming (no NLTK/spacy dependency) that
    catches "major"/"majoring", "attend"/"attendance",
    "require"/"requirement" without a real morphological analyzer.
    Found necessary via direct testing: plain set-intersection wrongly
    flagged a correct memory-grounded answer ("You are majoring in
    Computer Engineering") as off-topic against the question ("What
    major am I in?") purely because "major" != "majoring" as strings.
    """

    if a == b:
        return True

    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)

    return len(shorter) >= 4 and longer.startswith(shorter)


def _overlap(claim_words: set[str], evidence_words: set[str]) -> float:

    if not claim_words:
        return 1.0

    if not evidence_words:
        return 0.0

    matched = sum(1 for word in claim_words if any(_word_matches(word, other) for other in evidence_words))

    return matched / len(claim_words)


class VerificationService:

    def __init__(self, embedding_model=None):
        # Optional on purpose: without it verification still works, just
        # on word overlap alone (the pre-existing behaviour), so every
        # existing caller and test keeps working unchanged.
        self.embedding_model = embedding_model

    def verify(
        self,
        question: str,
        answer: str,
        evidence_documents: list[dict] | None = None,
        memory_text: str | None = None,
    ) -> VerificationResult:
        """Never raises -- see the module docstring's fail-open rationale."""

        try:
            return self._verify(question, answer, evidence_documents or [], memory_text)
        except Exception:

            return VerificationResult(
                passed=True,
                confidence="MEDIUM",
                answer_relevant=True,
                evidence_supported=0.5,
                citation_quality=1.0,
                hallucination_detected=False,
                unsupported_claims=[],
                issues=["verification_internal_error"],
                recommended_action=RecommendedAction.PASS,
                status="PARTIALLY_SUPPORTED",
                overlap=0.5,
            )

    def _verify(
        self,
        question: str,
        answer: str,
        evidence_documents: list[dict],
        memory_text: str | None,
    ) -> VerificationResult:

        doc_text = "\n".join(document.get("text", "") for document in evidence_documents)
        combined_text = f"{doc_text}\n{memory_text or ''}"

        legacy = legacy_verify(answer, combined_text)

        lowered = answer.strip().lower()
        is_refusal = any(marker in lowered for marker in _REFUSAL_MARKERS)

        if is_refusal:
            # A refusal already IS the correct, cautious behavior when
            # evidence is thin -- it should pass verification, not burn
            # a wasted regeneration attempt trying to "fix" it. Reported
            # as SUPPORTED (not the legacy helper's literal 0%-overlap
            # UNSUPPORTED) because nothing false was asserted -- the
            # public-facing status must not make an honest "I don't know"
            # look like a failed/unverified answer (the frontend shows a
            # "could not be fully verified" warning on anything else).
            return VerificationResult(
                passed=True,
                confidence="LOW",
                answer_relevant=True,
                evidence_supported=0.0,
                citation_quality=1.0,
                hallucination_detected=False,
                unsupported_claims=[],
                issues=["refusal"],
                recommended_action=RecommendedAction.PASS,
                status="SUPPORTED",
                overlap=legacy["overlap"],
            )

        doc_words = _content_words(doc_text)
        memory_words = _content_words(memory_text or "")
        combined_words = doc_words | memory_words

        question_words = _content_words(question)
        answer_words = _content_words(answer)

        if not question_words or not answer_words:
            # Nothing to judge relevance against -- e.g. a purely
            # numeric answer ("240 * 15 / 100 = 36.0") has zero
            # alphabetic content words and can't be meaningfully
            # compared to the question this way. Absence of a signal
            # is not the same as an off-topic signal.
            answer_relevant = True
        else:
            answer_relevant = _overlap(question_words, answer_words) >= 0.1

        evidence_numbers = _claim_numbers(combined_text)
        evidence_percents = {value for value in (_percent_value(number) for number in evidence_numbers) if value is not None}

        sentences = _split_sentences(answer)
        unsupported_claims = []
        supported_count = 0
        hallucination_detected = False

        # Per-chunk rather than one blob: a sentence should match the
        # passage it actually restates, not be diluted by everything else
        # that happened to be retrieved.
        semantic = _SemanticGrounding(
            self.embedding_model,
            [document.get("text", "") for document in evidence_documents] + ([memory_text] if memory_text else []),
            answer,
        )

        for sentence in sentences:

            sentence_numbers = _claim_numbers(sentence)
            bad_numbers = {
                number for number in sentence_numbers
                if not _number_supported(number, evidence_numbers, evidence_percents)
            }

            sentence_words = _content_words(sentence)
            sentence_overlap = _overlap(sentence_words, combined_words)

            # A pure-numeric sentence (no content words) has a
            # trivially "perfect" word overlap (nothing to disagree
            # on) -- the number check must be authoritative there, or
            # the calculator-mismatch case would never be caught. For a
            # sentence with real content words, only flag a number
            # mismatch when the sentence isn't otherwise well-grounded --
            # a sentence heavy with matching vocabulary that also states
            # a safely *derived* number (e.g. a percent complement not
            # already caught above) shouldn't be penalized twice.
            number_check_applies = not sentence_words or sentence_overlap < _NUMBER_CHECK_OVERLAP_CEILING

            if bad_numbers and number_check_applies:
                # A stated number that appears nowhere in the evidence
                # (and isn't a safe percent-complement of one that
                # does) -- this is what catches "calculator says 36,
                # the generated text says 37" and "evidence says 75%,
                # answer says 85%" alike, with no calculator-specific
                # code path needed.
                hallucination_detected = True
                unsupported_claims.append(sentence)
                continue

            if sentence_numbers and not bad_numbers:
                # Every numeric claim in this sentence is verified
                # (directly or via percent-complement) -- the objective,
                # checkable content matches even if the wording doesn't.
                # Found necessary via Phase 6's own golden dataset: "you
                # must attend at least 75%" and "may miss no more than
                # 25%" are the same fact, but share almost no vocabulary
                # ("attend" vs "miss"), so the word-overlap check alone
                # would still wrongly flag it despite the number being
                # correctly verified as the complement of 25.
                supported_count += 1
                continue

            if sentence_overlap >= 0.3 or semantic.supports(sentence):
                supported_count += 1
            else:
                unsupported_claims.append(sentence)

        evidence_supported = (supported_count / len(sentences)) if sentences else 1.0

        if evidence_documents:

            relevant_citations = sum(
                1
                for document in evidence_documents
                if _overlap(_content_words(document.get("text", "")), answer_words) >= _CITATION_RELEVANCE_FLOOR
                or not _content_words(document.get("text", ""))
            )
            citation_quality = relevant_citations / len(evidence_documents)

        else:
            citation_quality = 1.0 if memory_text else 0.0

        issues = []

        if hallucination_detected:
            issues.append("number_mismatch")

        # A grounded answer cannot meaningfully be "off topic" -- see
        # _RELEVANCE_GROUNDING_RESCUE. Without this, answering "What are
        # the ELCT401 regulations?" with the regulations themselves was
        # flagged off-topic and replaced with a fallback, purely because
        # the answer did not repeat the word "regulations".
        if not answer_relevant and evidence_supported < _RELEVANCE_GROUNDING_RESCUE:
            issues.append("off_topic")

        # Flag the sentences that failed, but only let them condemn the
        # answer when they are more than a tolerated minority -- a single
        # low-overlap closing line used to fail an otherwise perfect
        # answer, since `passed` is simply `not issues`.
        unsupported_ratio = (len(unsupported_claims) / len(sentences)) if sentences else 0.0

        if unsupported_ratio >= _UNSUPPORTED_CLAIM_TOLERANCE:
            issues.append("unsupported_claim")

        # Only counts against the answer when the answer isn't otherwise
        # fully grounded (e.g. via memory) -- retrieval runs unconditionally
        # for every knowledge-pipeline question, so irrelevant retrieved
        # documents coexisting with a correct, memory-grounded answer is
        # expected, not a defect (see Phase 3's memory-vs-document rule).
        # Same rescue as off_topic: citation quality is measured by
        # vocabulary reuse, so an answer that paraphrases its sources
        # scores badly here despite being properly grounded. Only treat
        # it as a defect when the grounding score agrees.
        if citation_quality < 0.34 and evidence_supported < _RELEVANCE_GROUNDING_RESCUE:
            issues.append("irrelevant_citation")

        if evidence_supported < VERIFICATION_CONFIDENCE_THRESHOLD:
            issues.append("low_grounding")

        passed = not issues

        if passed:
            action = RecommendedAction.PASS
        elif "off_topic" in issues:
            # Off-topic answers aren't worth revising -- a fresh
            # attempt or a safe fallback is more useful than patching
            # an answer to the wrong question. Keyed off the issue, not
            # the raw flag, so a grounded answer that merely shares
            # little vocabulary with the question is still revised
            # rather than discarded.
            action = RecommendedAction.FALLBACK
        elif hallucination_detected:
            # A specific wrong number in an otherwise on-topic answer
            # is exactly the correctable case revision exists for --
            # even if it's the answer's only sentence (evidence_supported
            # can be 0.0 there with nothing "wrong" about the rest).
            action = RecommendedAction.REVISE
        elif evidence_supported < 0.15:
            action = RecommendedAction.FALLBACK
        else:
            action = RecommendedAction.REVISE

        if passed:
            confidence_level = evaluate_confidence(legacy)["level"]
        elif action == RecommendedAction.FALLBACK:
            confidence_level = "LOW"
        else:
            confidence_level = "MEDIUM"

        return VerificationResult(
            passed=passed,
            confidence=confidence_level,
            answer_relevant=answer_relevant,
            evidence_supported=round(evidence_supported, 3),
            citation_quality=round(citation_quality, 3),
            hallucination_detected=hallucination_detected,
            unsupported_claims=unsupported_claims,
            issues=issues,
            recommended_action=action,
            status=legacy["status"],
            overlap=legacy["overlap"],
        )
