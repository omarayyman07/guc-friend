"""
Pure unit tests for VerificationService -- no network, no LLM. Every
check is deterministic (word-overlap + numeric extraction), so this
whole file is quota-free by design.
"""

from app.ai.verification.models import RecommendedAction
from app.ai.verification.service import VerificationService

svc = VerificationService()


def test_grounded_answer_passes():
    result = svc.verify(
        question="What is the remarking fee?",
        answer="The remarking fee is 1400 LE, charged if the letter grade does not change.",
        evidence_documents=[
            {
                "document": "Remarking regulations",
                "page": 1,
                "text": "The remarking fee is 1400 LE. It is charged only if the letter grade does not change after review.",
            }
        ],
    )

    assert result.passed is True
    assert result.recommended_action == RecommendedAction.PASS
    assert result.issues == []


def test_unsupported_claim_triggers_revise():
    result = svc.verify(
        question="What is the minimum attendance requirement?",
        answer=(
            "The minimum attendance requirement is 75 percent of tutorials. "
            "Students are automatically expelled after three absences."
        ),
        evidence_documents=[
            {"document": "Attendance policy", "page": 1, "text": "Students must attend at least 75 percent of tutorials."}
        ],
    )

    assert result.passed is False
    assert result.recommended_action == RecommendedAction.REVISE
    assert any("expelled" in claim for claim in result.unsupported_claims)


def test_hallucinated_number_is_detected():
    """A number stated in the answer that appears nowhere in evidence -- the calculator-mismatch case, generalized."""

    result = svc.verify(
        question="What is 15% of 240?",
        answer="240 * 15 / 100 = 37.0",
        evidence_documents=[{"document": "Calculator", "page": None, "text": "240 * 15 / 100 = 36.0"}],
    )

    assert result.passed is False
    assert result.hallucination_detected is True
    assert "number_mismatch" in result.issues


def test_calculator_mismatch_recommends_revise_not_fallback():
    """
    A single wrong number in an otherwise on-topic answer is exactly
    the correctable case revision exists for -- even for a one-sentence
    answer where evidence_supported alone would look like 0.0.
    """

    result = svc.verify(
        question="What is 15% of 240?",
        answer="240 * 15 / 100 = 37.0",
        evidence_documents=[{"document": "Calculator", "page": None, "text": "240 * 15 / 100 = 36.0"}],
    )

    assert result.recommended_action == RecommendedAction.REVISE


def test_correct_number_matches_calculator():
    result = svc.verify(
        question="What is 15% of 240?",
        answer="240 * 15 / 100 = 36.0",
        evidence_documents=[{"document": "Calculator", "page": None, "text": "240 * 15 / 100 = 36.0"}],
    )

    assert result.passed is True
    assert result.hallucination_detected is False


def test_relevant_citation_passes():
    result = svc.verify(
        question="What is the grading breakdown for Math 301?",
        answer="The grading breakdown includes a midterm, a final, and quizzes.",
        evidence_documents=[
            {"document": "MATH301 syllabus", "page": 1, "text": "Grading breakdown: midterm exam, final exam, and quizzes."}
        ],
    )

    assert result.citation_quality == 1.0
    assert "irrelevant_citation" not in result.issues


def test_irrelevant_citation_is_flagged():
    result = svc.verify(
        question="What is the grading breakdown for Math 301?",
        answer="The grading breakdown includes a midterm, a final, and quizzes.",
        evidence_documents=[
            {"document": "Parking rules", "page": 1, "text": "Parking permits cost 200 LE and are issued at the security office."}
        ],
    )

    assert result.citation_quality == 0.0
    assert "irrelevant_citation" in result.issues
    assert result.passed is False


def test_mostly_unused_citation_is_not_penalized():
    """
    A normal answer often only draws on part of what was retrieved --
    partial citation usage is expected, not a defect ("good sources,
    not maximum sources").
    """

    result = svc.verify(
        question="What is the minimum attendance requirement?",
        answer="The minimum attendance requirement is 75 percent of tutorials.",
        evidence_documents=[
            {"document": "Attendance policy", "page": 1, "text": "Students must attend at least 75 percent of tutorials."},
            {"document": "Unrelated parking rules", "page": 1, "text": "Parking permits cost 200 LE per semester."},
        ],
    )

    assert result.passed is True
    assert result.citation_quality == 0.5


def test_missing_evidence_recommends_fallback():
    result = svc.verify(
        question="What is the minimum attendance requirement?",
        answer="The library is open from nine in the morning until midnight daily.",
        evidence_documents=[
            {"document": "Attendance policy", "page": 1, "text": "Students must attend at least 75 percent of tutorials."}
        ],
    )

    assert result.passed is False
    assert result.recommended_action == RecommendedAction.FALLBACK
    assert result.answer_relevant is False


def test_refusal_passes_and_is_not_a_hallucination():
    """A clean refusal is the correct cautious behavior -- it should PASS, not burn a wasted revision attempt."""

    result = svc.verify(
        question="What is my student ID?",
        answer="I couldn't find enough information in the available GUC documents to answer that.",
        evidence_documents=[{"document": "Unrelated", "page": 1, "text": "completely unrelated content about parking"}],
    )

    assert result.passed is True
    assert result.recommended_action == RecommendedAction.PASS
    assert "refusal" in result.issues

    # Real bug found live: a correct, honest refusal must not be reported
    # to the client as "UNSUPPORTED" -- the frontend renders any non-
    # "SUPPORTED" status as a "could not be fully verified" warning,
    # which makes an intentionally cautious "I don't know" look like a
    # failed/unreliable answer instead of the correct behavior it is.
    assert result.legacy_dict()["status"] == "SUPPORTED"


def test_memory_grounded_claim_passes_without_document_support():
    """
    Personal-memory information must not be rejected just because it's
    absent from university documents -- the exact Phase 5 requirement.
    """

    result = svc.verify(
        question="What major am I in?",
        answer="You are majoring in Computer Engineering.",
        evidence_documents=[
            {"document": "Attendance policy", "page": 1, "text": "Students must attend at least 75 percent of tutorials."}
        ],
        memory_text="- User is a Computer Engineering major. (confidence: high)",
    )

    assert result.passed is True
    assert result.recommended_action == RecommendedAction.PASS


def test_comparison_style_answer_checks_each_claim():
    """Both sides of a comparison get checked -- one supported, one not."""

    result = svc.verify(
        question="Compare the two attendance rules.",
        answer=(
            "Students must attend at least 75 percent of tutorials. "
            "Students who miss a lecture must pay a fine of 500 LE."
        ),
        evidence_documents=[
            {"document": "Attendance policy", "page": 1, "text": "Students must attend at least 75 percent of tutorials."}
        ],
    )

    assert result.passed is False
    assert any("fine" in claim for claim in result.unsupported_claims)


def test_never_raises_on_empty_input():
    result = svc.verify(question="", answer="", evidence_documents=None, memory_text=None)

    assert result is not None
    assert isinstance(result.passed, bool)


def test_never_raises_on_malformed_evidence():
    result = svc.verify(
        question="What is the fee?",
        answer="The fee is 1400 LE.",
        evidence_documents=[{"document": "X"}],  # missing "text" and "page"
    )

    assert result is not None


# --- Regressions: verification used to reject correct answers ---------
#
# These pin the three false-positive sources found by probing the layer
# with real corpus evidence: a correct answer was being replaced by the
# "I couldn't verify that" fallback because it did not reuse the
# question's or the evidence's exact wording.


def test_grounded_answer_is_not_off_topic_just_for_not_echoing_the_question():
    """
    The evidence is retrieved *for* the question, so a well-grounded
    answer cannot be off topic. Answering "What are the ELCT401
    regulations?" with the regulations themselves shares no vocabulary
    with the question and used to be discarded as off-topic.
    """

    result = svc.verify(
        question="What are the ELCT401 regulations?",
        answer="No cross-attendance is allowed in tutorials or labs.",
        evidence_documents=[
            {
                "document": "ELCT401 Course Regulations",
                "page": 1,
                "text": "No cross-attendance is allowed in tutorials or labs.",
            }
        ],
    )

    assert "off_topic" not in result.issues
    assert result.passed is True
    assert result.recommended_action == RecommendedAction.PASS


def test_one_boilerplate_sentence_does_not_fail_an_otherwise_grounded_answer():
    """A closing offer to help is not a hallucination."""

    result = svc.verify(
        question="What are the ELCT401 regulations?",
        answer=(
            "No cross-attendance is allowed in tutorials or labs. "
            "Attendance is not recorded after the first 15 minutes of a session. "
            "Let me know if you would like more detail about any of these points."
        ),
        evidence_documents=[
            {
                "document": "ELCT401 Course Regulations",
                "page": 1,
                "text": (
                    "No cross-attendance is allowed in tutorials or labs. "
                    "Attendance is not recorded after the first 15 minutes of a session."
                ),
            }
        ],
    )

    assert result.passed is True


def test_wrong_number_is_caught_even_when_the_wording_matches_closely():
    """
    The number check used to be suppressed for sentences that closely
    matched the evidence -- exactly the dangerous case, since everything
    except the number is right.
    """

    result = svc.verify(
        question="When does attendance stop being recorded?",
        answer="Attendance is not recorded after the first 45 minutes of a session.",
        evidence_documents=[
            {
                "document": "ELCT401 Course Regulations",
                "page": 1,
                "text": "Attendance is not recorded after the first 15 minutes of a session.",
            }
        ],
    )

    assert result.hallucination_detected is True
    assert "number_mismatch" in result.issues
    assert result.passed is False


def test_paraphrased_answer_is_rescued_by_semantic_grounding():
    """
    The user-visible complaint this layer caused: "the answer is in the
    knowledge base but phrased differently" was being rejected. Word
    overlap cannot see that "arrive more than a quarter of an hour late"
    restates "after the first 15 minutes", so the local embedding model
    gets a second opinion. Uses the real model (local, no quota) --
    without it the service falls back to word overlap alone.
    """

    from app.ingestion.embeddings import EmbeddingModel

    semantic_svc = VerificationService(embedding_model=EmbeddingModel())

    result = semantic_svc.verify(
        question="What are the ELCT401 regulations?",
        answer=(
            "You cannot attend a different tutorial or lab group than your own. "
            "If you arrive more than a quarter of an hour late, your presence "
            "will no longer be registered."
        ),
        evidence_documents=[
            {
                "document": "ELCT401 Course Regulations",
                "page": 1,
                "text": (
                    "No cross-attendance is allowed in tutorials or labs. "
                    "Attendance is not recorded after the first 15 minutes of a session."
                ),
            }
        ],
    )

    assert result.passed is True
    assert result.evidence_supported == 1.0


def test_space_separated_thousands_is_one_number_not_two():
    """
    Live false positive: the model wrote the remarking fee as "1 400 LE".
    The number pattern split that into 1 and 400, and the phantom "400"
    -- absent from evidence saying "1400" -- was reported as a fabricated
    number, so a completely correct answer was replaced by the
    "I couldn't verify that" fallback.
    """

    from app.ai.verification.service import _claim_numbers

    assert _claim_numbers("A fee of 1 400 LE is added.") == {"1400"}
    # A count followed by a word must not absorb anything.
    assert _claim_numbers("within 3 working days") == set()

    result = svc.verify(
        question="What are the remarking regulations?",
        answer="A fee of 1 400 LE is added to the next tuition payment if the grade does not change.",
        evidence_documents=[
            {
                "document": "Remarking regulations",
                "page": 1,
                "text": "A fee of 1400 LE will be added to the next tuition payment if the letter grade does not change.",
            }
        ],
    )

    assert result.hallucination_detected is False
    assert "number_mismatch" not in result.issues
    assert result.passed is True


def test_number_ending_a_sentence_still_matches():
    # "...in room C7.301." used to extract as "301." (sentence period kept),
    # so an answer saying "C7.301" was flagged as a fabricated number.
    service = VerificationService()
    evidence = [{"text": "Quiz 2 for CSEN 401 is moved to Sunday at 10:00 in room C7.301.", "document": "e", "page": None}]
    result = service.verify(
        question="Where is the CSEN 401 quiz 2?",
        answer="CSEN 401 Quiz 2 is now in room C7.301 on Sunday at 10:00",
        evidence_documents=evidence,
    )
    assert "number_mismatch" not in result.issues
