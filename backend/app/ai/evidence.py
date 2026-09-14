"""
The typed view of what has always flowed through this pipeline as plain
dicts: retrieve() -> rerank() -> build_context() -> verify() ->
build_citations(). This is additive, not a replacement -- the
orchestrator's dict-based internals are unchanged and stay that way
(rewriting a stable, heavily-tested hot path purely for typing would be
exactly the kind of unjustified churn this project's own conventions
warn against). `EvidencePacket` exists for callers that want a real,
structured view of one turn's evidence -- the evaluation runner's new
Phase 8 metrics (metadata-filter accuracy, contradiction-resolution
accuracy) are the first such caller.
"""

from ..knowledge.models import EvidenceItem, EvidencePacket


def document_to_evidence_item(document: dict) -> EvidenceItem:

    return EvidenceItem(
        document_id=document.get("document_id"),
        document=document.get("document", "Unknown document"),
        title=document.get("title"),
        source=document.get("document"),
        page=document.get("page"),
        section=document.get("section"),
        chunk_id=document.get("chunk_id"),
        document_type=document.get("document_type"),
        authority=document.get("authority"),
        superseded=bool(document.get("superseded", False)),
        relevance=float(document.get("rerank_score", 0.0)),
        text=document.get("text", ""),
    )


def build_evidence_packet(context: dict) -> EvidencePacket:
    """Wraps context_manager.build_context()'s dict return -- resolved_evidence (post conflict-resolution) is what actually informed the answer."""

    resolved_evidence = context.get("resolved_evidence", context.get("evidence", []))

    return EvidencePacket(
        items=[document_to_evidence_item(document) for document in resolved_evidence],
        context_text=context.get("context_text", ""),
        conflicts=context.get("conflicts", []),
    )
