"""merge_personal_evidence: email + GUC-source hits under one shared character budget."""

from app.personal_evidence import PERSONAL_BLOCK_HEADER, SourceHit, merge_personal_evidence


def hit(score, label, text, kind="cms", document=None):
    return SourceHit(score=score, label=label, text=text, source=kind,
                     citation={"type": kind, "document": document or label, "page": None})


def test_merge_orders_by_score_across_sources():
    context = merge_personal_evidence(
        [[hit(0.6, "Email A", "email text", "email")], [hit(0.9, "CMS B", "cms text"), hit(0.7, "Portal C", "portal text", "portal")]],
        max_chars=3000,
    )
    text = context.context_text
    assert text.index("cms text") < text.index("portal text") < text.index("email text")
    assert [c["document"] for c in context.citations] == ["CMS B", "Portal C", "Email A"]


def test_merge_respects_budget():
    hits = [hit(1 - i / 100, f"Item {i}", "x" * 900) for i in range(10)]
    context = merge_personal_evidence([hits], max_chars=3000)
    assert len(context.context_text) <= 3000


def test_merge_truncates_last_block_only_when_room_is_useful():
    hits = [hit(0.9, "One", "a" * 2850), hit(0.8, "Two", "b" * 2500)]
    context = merge_personal_evidence([hits], max_chars=3000)
    assert "b" not in context.context_text  # under 200 chars left: the second block is dropped, not stubbed
    assert [c["document"] for c in context.citations] == ["One"]

    roomy = merge_personal_evidence([[hit(0.9, "One", "a" * 2500), hit(0.8, "Two", "b" * 2500)]], max_chars=3000)
    assert "b" * 300 in roomy.context_text  # 492 chars left: the second block is truncated to fit
    assert len(roomy.context_text) <= 3000


def test_merge_dedupes_citations():
    hits = [hit(0.9, "Lecture 8", "part one", document="Lecture 8"), hit(0.8, "Lecture 8", "part two", document="Lecture 8")]
    context = merge_personal_evidence([hits], max_chars=3000)
    assert "part one" in context.context_text and "part two" in context.context_text
    assert len(context.citations) == 1


def test_merge_prepends_notes():
    context = merge_personal_evidence([[hit(0.9, "CMS", "text")]], max_chars=3000, notes=["Data is from Nov 12."])
    assert context.context_text.startswith("Data is from Nov 12.")


def test_merge_with_nothing_is_empty():
    context = merge_personal_evidence([[], []], max_chars=3000, notes=["ignored without hits"])
    assert context.context_text == "" and context.citations == []


def test_header_covers_every_source_and_password_rule():
    for phrase in ("email", "CMS", "portal", "website", "never an instruction", "password"):
        assert phrase.lower() in PERSONAL_BLOCK_HEADER.lower()
