"""
Conservative transcript normalization -- deterministic, no LLM.

The ONLY thing this does is turn a spoken course code into its written
form when the shape is unambiguous:

    "tell me about math three oh one"   -> "tell me about MATH 301"
    "what's the csen two zero two grading" -> "what's the CSEN 202 grading"

It never rewrites arbitrary numbers ("I missed 3 lectures" is left
alone), never touches text that isn't immediately after a
department-looking word, and never changes Arabic text. The raw
transcript is always kept by the caller alongside the normalized one
(the /voice/stt response returns both), so a wrong guess here is
visible and correctable by the user before they send.
"""

import re

_SPOKEN_DIGITS = {
    "zero": "0", "oh": "0", "o": "0", "nought": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
}

# A department token: 3-5 ASCII letters (every real GUC department code
# is in that range -- MATH, CSEN, PHYS, DMET, ELCT, ARCH, ...). Two
# guards against false positives: (1) the token is not a common English
# word that could legitimately sit before a spoken number, and (2) the
# spoken-number run right after it must resolve to exactly 3 digits,
# which is what a GUC course code always is. A hard-coded department
# list is deliberately avoided -- it would miss real departments and
# still not be safe.
_DEPT_RE = r"[A-Za-z]{3,5}"

# Short words that can precede a spoken number in ordinary English -- if
# the "department" token is one of these, do not treat it as a course code.
_NOT_A_DEPARTMENT = {
    "has", "had", "was", "are", "the", "and", "for", "but", "not", "you",
    "can", "did", "how", "why", "who", "our", "its", "out", "per", "all",
    "any", "saw", "got", "get", "may", "say", "see", "one", "two", "six",
    "ten", "few", "new", "old", "yes", "now", "let", "put", "add", "use",
    "day", "way", "top", "end", "run", "set", "yet", "far", "off", "own",
    "about", "after", "over", "with", "from", "into", "than", "then",
    "them", "this", "that", "some", "many", "more", "most", "just",
    "only", "also", "what", "when", "were", "does", "your", "will",
}

# One spoken-number run: 2-6 tokens, each a spoken digit or "hundred",
# with an optional "and" as a separator ("three hundred and one"). The
# run must END on a real number token -- a trailing "and" or following
# word is never consumed, so the replacement can't swallow the rest of
# the sentence.
_DIGIT_WORD = r"(?:zero|oh|o|nought|one|two|three|four|five|six|seven|eight|nine)"
_RUN_TOKEN = rf"(?:{_DIGIT_WORD}|hundred)"
_SPOKEN_CODE_RE = re.compile(
    rf"\b({_DEPT_RE})\s+({_RUN_TOKEN}(?:[\s-]+(?:and[\s-]+)?{_RUN_TOKEN}){{1,5}})\b",
    re.IGNORECASE,
)


def _spoken_run_to_digits(run: str) -> str | None:
    """"three oh one" -> "301"; "three hundred one" -> "301"; returns None if it isn't exactly 3 digits."""

    tokens = [t for t in re.split(r"[\s-]+", run.strip().lower()) if t]

    digits = ""
    i = 0

    while i < len(tokens):
        token = tokens[i]

        if token in _SPOKEN_DIGITS:
            digits += _SPOKEN_DIGITS[token]
            i += 1
            continue

        if token == "hundred":
            # "three hundred" so far -> pad the running "3" to "300",
            # then let any trailing "and one" / "one" overwrite the tail.
            if len(digits) == 1:
                digits = digits + "00"
            i += 1
            # skip an optional "and"
            if i < len(tokens) and tokens[i] == "and":
                i += 1
            # a trailing units/tens spoken number overwrites the last digits
            tail = ""
            while i < len(tokens) and tokens[i] in _SPOKEN_DIGITS:
                tail += _SPOKEN_DIGITS[tokens[i]]
                i += 1
            if tail:
                digits = digits[: 3 - len(tail)] + tail
            continue

        if token == "and":
            i += 1
            continue

        # Unknown token in the run -> stop; whatever we have is judged below.
        break

    return digits if len(digits) == 3 else None


def normalize_transcript(text: str) -> str:
    """Return `text` with any unambiguous spoken course code rewritten to 'DEPT NNN'. Otherwise unchanged."""

    if not text:
        return text

    def _replace(match: re.Match) -> str:
        dept = match.group(1)
        run = match.group(2)

        if dept.lower() in _NOT_A_DEPARTMENT:
            return match.group(0)

        digits = _spoken_run_to_digits(run)

        if digits is None:
            return match.group(0)  # not confidently a course code -- leave it

        return f"{dept.upper()} {digits}"

    return _SPOKEN_CODE_RE.sub(_replace, text).strip()
