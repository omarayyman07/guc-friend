HIGH = "HIGH"
MEDIUM = "MEDIUM"
LOW = "LOW"

# Passed as extra_instructions on a regeneration attempt after a
# verification failure. Not shown to the user; it only steers the
# next generation to be more careful.
CAUTIOUS_REGENERATION_GUIDANCE = """
Your previous attempt may have included claims not clearly supported
by the evidence above. Answer again, being extra careful to:
- State only what the evidence directly supports.
- Use cautious wording ("according to the available documents...")
  rather than flat assertions where the evidence is thin.
- Clearly say if the evidence doesn't fully answer the question,
  rather than filling the gap with a plausible-sounding guess.
"""


def evaluate(verification: dict | None) -> dict:
    """
    Translates the verifier's SUPPORTED/PARTIALLY_SUPPORTED/UNSUPPORTED
    status into a confidence level and, for the low-confidence case,
    guidance text for a stricter regeneration attempt. This never
    turns low confidence into false certainty -- LOW always carries
    guidance to hedge, never guidance to sound more sure.
    """

    if verification is None:
        # Nothing was generated against evidence (e.g. a greeting) --
        # there's nothing to be uncertain about.
        return {"level": HIGH, "guidance": None}

    status = verification.get("status")

    if status == "SUPPORTED":
        return {"level": HIGH, "guidance": None}

    if status == "PARTIALLY_SUPPORTED":
        return {"level": MEDIUM, "guidance": None}

    return {"level": LOW, "guidance": CAUTIOUS_REGENERATION_GUIDANCE}
