from app.ai.verifier import verify, SUPPORTED, PARTIALLY_SUPPORTED, UNSUPPORTED


def test_answer_fully_grounded_in_context():
    context = (
        "The remarking deadline is three working days after the exam "
        "result is announced. The fee is 1400 LE."
    )
    answer = "The remarking deadline is three working days, and the fee is 1400 LE."

    result = verify(answer, context)

    assert result["status"] == SUPPORTED


def test_refusal_answer_is_unsupported():
    answer = (
        "I couldn't find enough information in the available GUC "
        "documents to answer that."
    )

    result = verify(answer, context="completely unrelated content about parking")

    assert result["status"] == UNSUPPORTED
    assert result["overlap"] == 0.0


def test_answer_unrelated_to_context_is_unsupported():
    context = "Math 301 covers calculus and differential equations."
    answer = "The library is open from nine in the morning until midnight daily."

    result = verify(answer, context)

    assert result["status"] == UNSUPPORTED


def test_partially_overlapping_answer():
    context = "Math 301 covers calculus and differential equations and Fourier series."
    answer = (
        "Math 301 covers calculus, plus several unrelated general topics "
        "about student life and campus dining halls and parking."
    )

    result = verify(answer, context)

    assert result["status"] in {PARTIALLY_SUPPORTED, UNSUPPORTED}


def test_empty_answer_is_trivially_supported():
    result = verify("", context="anything")

    assert result["status"] == SUPPORTED
