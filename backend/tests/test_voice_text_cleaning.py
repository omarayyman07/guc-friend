"""Pure tests for clean_for_speech -- no network, no providers."""

from app.voice.text_cleaning import clean_for_speech


def test_strips_markdown_emphasis_and_headings():
    text = "## Grading\n\nThe **midterm** is _25%_ and the ***final*** is 40%."
    out = clean_for_speech(text)

    assert "**" not in out and "_" not in out and "#" not in out
    assert "midterm" in out and "25%" in out and "40%" in out
    assert "final" in out


def test_removes_code_fences_and_keeps_inline_code_content():
    text = "Run this:\n```\npython manage.py list\n```\nThe flag is `--hours`."
    out = clean_for_speech(text)

    assert "```" not in out
    assert "--hours" in out
    assert "code block" in out.lower()


def test_unwraps_markdown_links_and_drops_bare_urls():
    text = "See the [academic regulations](https://guc.edu.eg/reg.pdf) and https://example.com/x."
    out = clean_for_speech(text)

    assert "academic regulations" in out
    assert "https://" not in out
    assert "(link)" in out


def test_drops_bracketed_citation_markers():
    text = "Students must register by week 2 [Source]. The fee is 500 EGP [p. 14]."
    out = clean_for_speech(text)

    assert "[Source]" not in out and "[p. 14]" not in out
    assert "week 2" in out and "500 EGP" in out


def test_preserves_numbers_percentages_and_course_codes():
    text = "For **MATH 301** you may miss no more than 25% of tutorials (CSEN 202 is 15%)."
    out = clean_for_speech(text)

    assert "MATH 301" in out
    assert "CSEN 202" in out
    assert "25%" in out and "15%" in out


def test_preserves_arabic_text():
    text = "**سياسة الحضور**: يجب ألا تتجاوز نسبة الغياب 25%."
    out = clean_for_speech(text)

    assert "سياسة الحضور" in out
    assert "25%" in out
    assert "**" not in out


def test_flattens_table_pipes():
    text = "| Component | Weight |\n| --- | --- |\n| Midterm | 25% |"
    out = clean_for_speech(text)

    assert "|" not in out
    assert "Midterm" in out and "25%" in out


def test_empty_and_whitespace_only():
    assert clean_for_speech("") == ""
    assert clean_for_speech("   \n\n  ") == ""


def test_does_not_crash_on_unbalanced_markdown():
    # A stray ** or ` should not raise.
    out = clean_for_speech("This is **not closed and `also not closed")
    assert "not closed" in out
