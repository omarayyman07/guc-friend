"""
Deterministic query normalization, identifier extraction, and bounded
expansion -- no network, no LLM.
"""

from app.rag.normalization import (
    extract_identifiers,
    is_historical_query,
    normalize_course_code,
    normalize_query,
    normalize_whitespace_case,
)


def test_course_code_formatting_variants_normalize_equal():
    assert normalize_course_code("MATH301") == "MATH 301"
    assert normalize_course_code("MATH 301") == "MATH 301"
    assert normalize_course_code("Math-301") == "MATH 301"
    assert normalize_course_code("what is math301 about?") == "MATH 301"


def test_no_course_code_returns_none():
    assert normalize_course_code("what is the attendance policy?") is None


def test_normalize_whitespace_case_collapses_and_trims():
    assert normalize_whitespace_case("  What   is\n\tMath 301  ") == "What is Math 301"


def test_extract_identifiers_finds_course_code_and_numbers():
    identifiers = extract_identifiers("MATH 301 requires at least 75% attendance out of 20 tutorials.")

    assert "MATH301" in identifiers
    assert "75" in identifiers
    assert "20" in identifiers


def test_extract_identifiers_empty_for_no_identifiers():
    assert extract_identifiers("no identifiers in this sentence at all") == []


def test_is_historical_query_detects_explicit_year():
    assert is_historical_query("What was the attendance policy in 2023?") is True


def test_is_historical_query_detects_explicit_phrase():
    assert is_historical_query("What did the policy used to say?") is True


def test_is_historical_query_false_for_ordinary_present_tense_question():
    assert is_historical_query("What is the current attendance policy?") is False
    assert is_historical_query("What was the fee for the CSEN202 assignment?") is False


def test_normalize_query_preserves_original():
    result = normalize_query("  what about MATH301?  ")

    assert result.original == "  what about MATH301?  "
    assert result.normalized == "what about MATH301?"


def test_normalize_query_detects_course_code():
    result = normalize_query("what about MATH301?")

    assert result.course_code == "MATH 301"


def test_normalize_query_expansion_is_bounded():
    result = normalize_query("what about MATH301 at the GUC?", max_expansions=2)

    assert len(result.expansions) <= 2


def test_normalize_query_no_expansions_for_a_plain_question():
    result = normalize_query("what are the graduation requirements?")

    assert result.expansions == []
