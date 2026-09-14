from app.ai.confidence import evaluate, HIGH, MEDIUM, LOW


def test_no_verification_is_high_confidence():
    result = evaluate(None)

    assert result["level"] == HIGH
    assert result["guidance"] is None


def test_supported_is_high_confidence():
    result = evaluate({"status": "SUPPORTED", "overlap": 0.9})

    assert result["level"] == HIGH
    assert result["guidance"] is None


def test_partially_supported_is_medium_confidence():
    result = evaluate({"status": "PARTIALLY_SUPPORTED", "overlap": 0.4})

    assert result["level"] == MEDIUM
    assert result["guidance"] is None


def test_unsupported_is_low_confidence_with_guidance():
    result = evaluate({"status": "UNSUPPORTED", "overlap": 0.0})

    assert result["level"] == LOW
    assert result["guidance"] is not None


def test_low_confidence_guidance_never_encourages_false_certainty():
    result = evaluate({"status": "UNSUPPORTED", "overlap": 0.0})

    guidance = result["guidance"].lower()

    assert "cautious" in guidance or "hedge" in guidance or "clearly say" in guidance
