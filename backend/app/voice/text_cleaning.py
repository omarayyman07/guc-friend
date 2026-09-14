"""
Turn a displayed answer into something that reads aloud cleanly --
deterministic, no LLM. The displayed text stays authoritative; this is
only what the TTS provider is asked to speak.

Removes what shouldn't be spoken literally (markdown syntax, code
fences, URLs, bracketed citation markers, table pipes) while keeping
all the meaning -- numbers, percentages, course codes, and Arabic are
never touched.
"""

import re

_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_BARE_URL_RE = re.compile(r"https?://\S+")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_LIST_BULLET_RE = re.compile(r"^\s{0,4}[-*+]\s+", re.MULTILINE)
_EMPHASIS_RE = re.compile(r"(\*\*|\*|__|_)(?=\S)(.+?)(?<=\S)\1", re.DOTALL)
# A leftover citation-style marker like "[Source]", "[1]", "[p. 14]".
_BRACKET_MARKER_RE = re.compile(r"\[[^\]]{0,40}\]")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$", re.MULTILINE)
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")
_MULTINEWLINE_RE = re.compile(r"\n{3,}")


def clean_for_speech(text: str) -> str:

    if not text:
        return ""

    cleaned = text

    cleaned = _CODE_FENCE_RE.sub(" (code block) ", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _BARE_URL_RE.sub(" (link) ", cleaned)

    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _LIST_BULLET_RE.sub("", cleaned)

    # Emphasis: keep unwrapping until stable (handles ***bold italic***).
    for _ in range(3):
        new = _EMPHASIS_RE.sub(r"\2", cleaned)
        if new == cleaned:
            break
        cleaned = new

    cleaned = _TABLE_SEPARATOR_RE.sub("", cleaned)
    cleaned = cleaned.replace("|", ", ")

    cleaned = _BRACKET_MARKER_RE.sub("", cleaned)

    cleaned = _MULTISPACE_RE.sub(" ", cleaned)
    cleaned = _MULTINEWLINE_RE.sub("\n\n", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.splitlines())

    return cleaned.strip()
