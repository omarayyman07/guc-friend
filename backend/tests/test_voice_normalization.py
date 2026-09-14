"""Pure tests for normalize_transcript -- conservative spoken-course-code rewriting only."""

from app.voice.normalization import normalize_transcript


def test_rewrites_spoken_course_code_oh_form():
    assert normalize_transcript("tell me about math three oh one") == "tell me about MATH 301"


def test_rewrites_spoken_course_code_zero_form_mid_sentence():
    assert normalize_transcript("what is the csen two zero two grading") == "what is the CSEN 202 grading"


def test_rewrites_hundred_form():
    assert normalize_transcript("the grading for math three hundred one") == "the grading for MATH 301"
    assert normalize_transcript("math three hundred and one prerequisites") == "MATH 301 prerequisites"


def test_uppercases_only_the_department_token():
    out = normalize_transcript("please tell me about phys one zero one thanks")
    assert out == "please tell me about PHYS 101 thanks"


def test_leaves_written_course_codes_untouched():
    assert normalize_transcript("MATH 301 attendance policy") == "MATH 301 attendance policy"
    assert normalize_transcript("what about CSEN 202") == "what about CSEN 202"


def test_does_not_rewrite_arbitrary_numbers():
    assert normalize_transcript("I missed three lectures last week") == "I missed three lectures last week"
    assert normalize_transcript("there are two exams and one quiz") == "there are two exams and one quiz"


def test_does_not_treat_common_english_words_as_departments():
    for phrase in ["has three oh one", "was two zero two", "for one two three", "the three oh one"]:
        assert normalize_transcript(phrase) == phrase


def test_requires_exactly_three_digits():
    # "one two" -> 2 digits, "one two three four" -> 4 digits: neither is a course code.
    assert normalize_transcript("code one two here") == "code one two here"
    assert normalize_transcript("dept one two three four") == "dept one two three four"


def test_arabic_passes_through_unchanged():
    text = "أخبرني عن سياسة الحضور"
    assert normalize_transcript(text) == text


def test_handles_multiple_codes_in_one_sentence():
    out = normalize_transcript("compare math three oh one and csen two zero two")
    assert out == "compare MATH 301 and CSEN 202"


def test_empty_input():
    assert normalize_transcript("") == ""
