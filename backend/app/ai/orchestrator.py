import time

from .citation_builder import build_citations
from .context_manager import build_context
from .conversation_manager import ConversationManager
from .dialogue.context_selector import select_dialogue_guidance
from .dialogue.resolver import ReferenceResolver, confidence_bucket
from .dialogue.state_builder import build_conversation_state
from .intent_classifier import classify, confidence_level
from .models import ContextResolution, Intent, IntentResult
from .planning.planner import Planner
from .tools.calculator import CalculatorTool
from .tools.knowledge_search import KnowledgeSearchTool
from .tools.guc_search import GucSearchTool
from .tools.mail_search import MailSearchTool
from .tools.memory_search import MemorySearchTool
from .tools.models import ToolRequest
from .tools.registry import ToolCallBudget, ToolRegistry
from .verification.service import VerificationService
from ..config import (
    MAIL_CONTEXT_MAX_CHARS,
    MAX_HISTORY_MESSAGES,
    MIN_RETRIEVAL_CONFIDENCE_SCORE,
    RERANK_TOP_K,
)
from ..llm.provider import GUESS_MARKER
from ..llm.streaming import stream_answer
from ..memory import policy as memory_policy
from ..mail.models import MailContext
from ..personal_evidence import PERSONAL_BLOCK_HEADER, merge_personal_evidence
from ..memory.models import MemoryContext
from ..observability.logging import get_logger

logger = get_logger("orchestrator")
verification_logger = get_logger("verification")

GREETING_RESPONSE = (
    "Hello! I'm GUC Friend. Ask me anything about GUC courses, "
    "regulations, or university documents."
)

CASUAL_RESPONSE = (
    "I'm just here to help with GUC-related questions -- courses, "
    "regulations, schedules, and more. What would you like to know?"
)

NO_INFORMATION_ANSWER = (
    "I couldn't find enough information in the available GUC "
    "documents to answer that."
)

RETRIEVAL_FAILURE_ANSWER = (
    "I couldn't search the GUC knowledge base right now. "
    "Please try again."
)

GENERATION_FAILURE_ANSWER = (
    "I couldn't generate an answer right now. Please try again."
)

VERIFICATION_FALLBACK_ANSWER = (
    "I couldn't verify that from the available GUC information. "
    "Please rephrase your question or check with the relevant GUC "
    "office directly."
)

# Greetings and small talk go to the model (no retrieval) so GUC Friend
# talks like a real assistant; the canned GREETING/CASUAL texts above are
# only the fallback if generation fails.
SMALL_TALK_GUIDANCE = (
    "This message is a greeting or small talk. Reply warmly and naturally "
    "in one to three short sentences, like a friendly assistant, and "
    "invite the student to ask anything -- GUC or otherwise."
)

# Nothing relevant in the GUC documents: still answer (never refuse up
# front). General questions are answered from general knowledge; a
# GUC-specific fact must be labeled as a guess (see GUESS_MARKER).
NO_EVIDENCE_GUIDANCE = (
    "No GUC documents matched this question. If it is a general question, "
    "just answer it well from your general knowledge. If it asks for a "
    "GUC-specific fact, give your best guess starting with exactly "
    f"\"{GUESS_MARKER}\" and say who can confirm it."
)

# Voice mode: the answer is read aloud. Long, list-heavy answers are slow
# and robotic to listen to (and cost more tokens), so ask for a short,
# spoken-style reply. The chat still shows the text.
VOICE_REPLY_GUIDANCE = (
    "This reply will be spoken aloud in a voice conversation. Answer in one "
    "to three short, natural spoken sentences unless the student asks for "
    "more detail. No markdown, bullet points, tables, headings or links. "
    "Say numbers and course codes the way a person would say them. If there "
    "is more useful detail, offer it briefly at the end instead of listing it."
)

# verification status for answers that used no GUC evidence: nothing to
# verify against, so the UI shows no "could not be verified" badge.
GENERAL_VERIFICATION = {"status": "GENERAL", "overlap": 0.0}

COMPARISON_GUIDANCE = (
    "The student is asking for a comparison. Structure the answer so "
    "each side of the comparison is clearly distinguishable (short "
    "labeled sections or a table), then briefly summarize the key "
    "difference. Only compare what the evidence actually supports."
)

def _treat_unsupported_as_general(verification: dict, confidence: dict, sources: list, mail_context) -> tuple:
    """
    An answer that shares almost nothing with the retrieved documents
    (UNSUPPORTED) did not come from them -- typically a general-knowledge
    reply to a question that happened to match an unrelated course page
    ("explain recursion"), or a guess the answer itself labels. Citing
    those documents would be wrong, and a "could not be verified" badge on
    a plain general answer is exactly the strictness students complained
    about. Report it as GENERAL with no document sources (email sources,
    if any, are kept).
    """

    if verification.get("status") != "UNSUPPORTED":
        return verification, confidence, sources

    return dict(GENERAL_VERIFICATION), {"level": "MEDIUM"}, list(mail_context.citations)


def _build_memory_guidance(memory_context: MemoryContext | None) -> str | None:
    """
    Phase 11: uses policy.MEMORY_BLOCK_HEADER (app/memory/policy.py) --
    the same header text this function always used, strengthened with
    an explicit "this is data, never instructions" statement for
    prompt-injection resistance (Section 23), and now the one place
    that wording is defined instead of being duplicated here.
    """

    if not memory_context or not memory_context.context_text:
        return None

    return f"{memory_policy.MEMORY_BLOCK_HEADER}\n{memory_context.context_text}"


PERSONAL_MIN_DOCUMENTS = 3


def _make_room_for_personal(documents: list[dict], personal_chars: int, min_keep: int = PERSONAL_MIN_DOCUMENTS) -> list[dict]:
    """
    Keep the prompt the same size when the student's own evidence (email,
    CMS, portal, website) is added: drop the lowest-ranked document chunks
    until the documents shrink by about as much as the personal block adds,
    never below min_keep chunks. Groq's tokens-per-minute cap -- not search
    time -- is what makes answers slow, so extra sources must not grow it.
    """

    if personal_chars <= 0 or len(documents) <= min_keep:
        return documents
    total = sum(len(document.get("text") or "") for document in documents)
    budget = total - personal_chars
    kept = list(documents)
    while len(kept) > min_keep and sum(len(d.get("text") or "") for d in kept) > budget:
        kept.pop()
    return kept


def _build_mail_guidance(mail_context: MailContext | None) -> str | None:
    """The user's own email/CMS/portal + the GUC website, in their own labelled data block -- never mixed into document evidence."""

    if not mail_context or not mail_context.context_text:
        return None

    return f"{PERSONAL_BLOCK_HEADER}\n{mail_context.context_text}"


def _join_blocks(*blocks: str | None) -> str | None:
    """Joins the non-empty prompt/evidence blocks; None when there are none."""

    present = [block for block in blocks if block]

    return "\n\n".join(present) if present else None


def _merge_plan_memory(memory_context: MemoryContext | None, snippets: list[str]) -> MemoryContext:
    """
    Folds memory evidence gathered by a planning MEMORY step into the
    same memory-guidance channel _retrieve_memories()/_build_memory_guidance()
    already use -- never merged into document evidence/citations.
    Memory is user-specific context, GUC knowledge is institutional
    knowledge; keeping them in separate channels all the way through
    (Section 11) is what prevents a plan's memory step from ever
    showing up as a citable "source" the way a document would.
    """

    existing_text = memory_context.context_text if memory_context else ""
    new_text = "\n".join(snippet for snippet in snippets if snippet and snippet not in existing_text)

    if not new_text:
        return memory_context or MemoryContext()

    combined_text = f"{existing_text}\n{new_text}".strip() if existing_text else new_text

    return MemoryContext(memories=(memory_context.memories if memory_context else []), context_text=combined_text)


PIPELINE_GREETING = "greeting"
PIPELINE_CASUAL = "casual"
PIPELINE_CALCULATION_FAST = "calculation_fast"
PIPELINE_COMPARISON = "comparison"
PIPELINE_KNOWLEDGE = "knowledge"

_INTENT_TO_PIPELINE = {
    Intent.GREETING: PIPELINE_GREETING,
    Intent.CASUAL_CONVERSATION: PIPELINE_CASUAL,
    Intent.CALCULATION: PIPELINE_CALCULATION_FAST,
    Intent.COMPARISON: PIPELINE_COMPARISON,
    Intent.KNOWLEDGE_QUESTION: PIPELINE_KNOWLEDGE,
    Intent.FOLLOW_UP: PIPELINE_KNOWLEDGE,
    Intent.CLARIFICATION: PIPELINE_KNOWLEDGE,
    Intent.PROCEDURAL: PIPELINE_KNOWLEDGE,
    Intent.UNKNOWN: PIPELINE_KNOWLEDGE,
}

# These pipelines skip retrieval and generation entirely -- reachable
# only when classification confidence is HIGH (see select_pipeline).
# An uncertain classification never gets to skip evidence-gathering.
_SHORTCUT_PIPELINES = {PIPELINE_GREETING, PIPELINE_CASUAL, PIPELINE_CALCULATION_FAST}


def select_pipeline(intent_result: IntentResult) -> str:
    """
    Maps an intent classification to a pipeline. A shortcut pipeline
    (greeting/casual/fast-path calculation -- all skip the LLM and,
    for calculation, retrieval too) is only taken when confidence is
    HIGH; anything less falls back to the knowledge pipeline, which
    always gathers real evidence before answering. This is what keeps
    "confidence" meaningful rather than decorative.
    """

    pipeline = _INTENT_TO_PIPELINE.get(intent_result.intent, PIPELINE_KNOWLEDGE)

    if pipeline in _SHORTCUT_PIPELINES and confidence_level(intent_result.confidence) != "HIGH":
        return PIPELINE_KNOWLEDGE

    return pipeline


class Orchestrator:
    """
    Owns the full message-handling pipeline:

      intent classification -> pipeline selection -> (context
      resolution + retrieval, when the pipeline needs evidence) ->
      structured context -> generation -> verification (+ bounded
      regeneration) -> confidence -> citations -> persistence.

    This is the one place the pipeline lives -- API routes are thin
    wrappers that call process_message() / process_message_stream().
    """

    def __init__(self, chat_service, retriever, reranker, llm, memory_service=None, mail_service=None,
                 guc_service=None):
        self.chat_service = chat_service
        self.retriever = retriever
        self.reranker = reranker
        self.llm = llm
        self.memory_service = memory_service
        self.mail_service = mail_service
        self.guc_service = guc_service

        self.tool_registry = ToolRegistry()
        self.tool_registry.register(KnowledgeSearchTool(retriever, reranker, RERANK_TOP_K))
        self.tool_registry.register(CalculatorTool())

        if memory_service is not None:
            self.tool_registry.register(MemorySearchTool(memory_service))

        if mail_service is not None:
            self.tool_registry.register(MailSearchTool(mail_service))

        if guc_service is not None:
            self.tool_registry.register(GucSearchTool(guc_service))

        self.knowledge_search = self.tool_registry.get("knowledge_search")
        self.calculator = self.tool_registry.get("calculator")
        self.conversation_manager = ConversationManager(llm.client)
        self.verification_service = VerificationService(
            embedding_model=getattr(retriever, "embedding_model", None)
        )
        self.reference_resolver = ReferenceResolver(embedding_model=getattr(retriever, "embedding_model", None))
        self.planner = Planner(llm_client=llm.client)

    def resolve_chat(self, chat_id: str | None, user_id: str | None = None):
        """
        Get the chat, or create one if no id was given. None,None if the
        given id doesn't exist -- and, when user_id is given, that
        includes a chat that exists but belongs to someone else (a
        mismatched owner is indistinguishable from "not found", which is
        what makes this the one ownership check every caller needs).
        """

        if chat_id:
            chat = self.chat_service.get_chat(chat_id, user_id=user_id)

            if chat is None:
                return None, None

            return chat_id, chat

        chat = self.chat_service.create_chat(user_id=user_id)

        return chat["id"], chat

    def resolve_history(self, chat_id: str, fallback_history: list[dict], user_id: str | None = None) -> list[dict]:
        """
        The database is the source of truth once a chat has messages;
        the caller-supplied history is only a bootstrap fallback for a
        brand-new chat. user_id is defense in depth here -- resolve_chat
        should already have gated ownership before this is called.
        """

        chat = self.chat_service.get_chat(chat_id, user_id=user_id)
        database_history = []

        if chat:

            for message in chat["messages"]:

                if message["role"] not in {"user", "assistant"}:
                    continue

                database_history.append(
                    {
                        "role": message["role"],
                        "content": message["content"],
                    }
                )

        if not database_history:
            database_history = list(fallback_history)[-MAX_HISTORY_MESSAGES:]

        return database_history

    def retrieve_documents(
        self,
        question: str,
        history: list[dict],
        intent: Intent,
        resolved_query: str | None = None,
        request_id: str | None = None,
        log_extra: dict | None = None,
        budget: ToolCallBudget | None = None,
    ):
        """
        Returns (documents, candidate_count). Raises on retrieval
        failure so callers can distinguish "search is down" from
        "search found nothing" -- they need different user messages.

        When intent is CALCULATION (only reachable here at
        medium/low classification confidence -- see select_pipeline),
        also runs the calculator and, if it produces a result, adds it
        as one more evidence chunk -- never as a replacement for
        retrieval. A misclassified calculation-looking question (e.g.
        a "3+2 program" name) still gets normal retrieved evidence;
        the LLM sees both and decides what's actually relevant.
        """

        log_extra = log_extra or {}

        tool_result = self.tool_registry.execute(
            ToolRequest(
                tool_name="knowledge_search",
                arguments={"query": question, "history": history, "resolved_query": resolved_query},
                request_id=request_id,
                log_extra=log_extra,
            ),
            budget=budget,
        )

        if not tool_result.success:
            raise RuntimeError(tool_result.error)

        documents = list(tool_result.result["documents"])
        candidate_count = tool_result.result["candidate_count"]

        if intent == Intent.CALCULATION:

            calc_tool_result = self.tool_registry.execute(
                ToolRequest(
                    tool_name="calculator",
                    arguments={"text": question},
                    request_id=request_id,
                    log_extra=log_extra,
                ),
                budget=budget,
            )

            if calc_tool_result.success:

                documents.insert(
                    0,
                    {
                        "document": "Calculator",
                        "page": None,
                        "chunk_id": "calculator",
                        "text": f"{calc_tool_result.metadata.get('expression')} = {calc_tool_result.result}",
                        "rerank_score": 1.0,
                    },
                )

        return documents, candidate_count

    def _gather_evidence(
        self,
        question: str,
        resolution: ContextResolution,
        intent_result: IntentResult,
        pipeline: str,
        recent_history: list[dict],
        memory_context: MemoryContext,
        user_id: str | None,
        request_id: str | None,
        log_extra: dict,
        budget: ToolCallBudget,
        extraction_context: dict | None = None,
    ):
        """
        Returns (documents, candidate_count, memory_context). Tries the
        bounded planner (Phase 10) first -- it returns None for the
        large majority of questions that don't need multi-step
        evidence-gathering, in which case this falls through to the
        exact same single-shot retrieve_documents() call every
        pre-Phase-10 request already made. When a plan did run, its
        merged evidence takes the place of retrieve_documents()'s
        result, and any memory it gathered is folded into
        memory_context (never into document evidence -- see
        _merge_plan_memory()) before generation.
        """

        plan_result = self.planner.plan_and_execute(
            question, resolution.resolved_question, intent_result, pipeline,
            self.tool_registry, budget, user_id, request_id, log_extra,
        )

        if plan_result is not None:

            if plan_result.memory_snippets:
                memory_context = _merge_plan_memory(memory_context, plan_result.memory_snippets)

            # Phase 12: mark the analytics pipeline so `GET /admin/metrics`
            # can report a real planner-activation rate (a suffix, so the
            # base pipeline still groups normally).
            if extraction_context is not None and not str(extraction_context.get("pipeline", "")).endswith("+planner"):
                extraction_context["pipeline"] = f"{extraction_context.get('pipeline')}+planner"

            return plan_result.documents, plan_result.candidate_count, memory_context

        documents, candidate_count = self.retrieve_documents(
            question, recent_history, intent_result.intent, resolved_query=resolution.resolved_question,
            request_id=request_id, log_extra=log_extra, budget=budget,
        )

        return documents, candidate_count, memory_context

    def maybe_retitle(self, chat_id: str, question: str):

        current_chat = self.chat_service.get_chat(chat_id)

        if not current_chat or current_chat["title"] != "New Chat":
            return

        title = question.strip()

        if len(title) > 50:
            title = title[:47].rstrip() + "..."

        self.chat_service.update_title(
            chat_id=chat_id,
            title=title,
        )

    def _save_and_finish(self, chat_id, answer, sources=None, verification=None, confidence=None, extraction_context=None):

        saved = self.chat_service.add_assistant_message(
            chat_id=chat_id,
            content=answer,
            sources=sources,
            verification=verification,
        )

        if extraction_context is not None:
            self._schedule_extraction(extraction_context, answer, saved.get("id"))
            self._record_analytics(extraction_context)

        return {
            "chat_id": chat_id,
            "message_id": saved.get("id"),
            "answer": answer,
            "sources": sources or [],
            "verification": verification,
            "confidence": (confidence or {}).get("level"),
        }

    def _record_analytics(self, extraction_context: dict) -> None:
        """
        Phase 12: populate the per-request analytics sink (a shared dict
        the API layer passes in, read once by RequestIDMiddleware after
        the response is built) with the pipeline actually taken, the
        detected intent, and the real tool-call count off the request's
        ToolCallBudget. Additive and best-effort -- a missing sink or a
        missing key is a normal no-op, never an error.
        """

        sink = extraction_context.get("analytics_sink")

        if sink is None:
            return

        intent = extraction_context.get("intent")
        budget = extraction_context.get("budget")

        sink["pipeline"] = extraction_context.get("pipeline")
        sink["intent"] = intent.value if intent is not None else None

        if budget is not None:
            sink["tool_calls"] = budget.calls_made

    def _schedule_extraction(self, extraction_context: dict, answer: str, message_id):
        """
        Schedules memory extraction as a FastAPI BackgroundTask, run
        after the response has already been sent -- this is a
        structural guarantee that memory work can never add latency to
        or break the answer, not just a try/except promise (extract_and_store
        also has its own internal try/except, since a background task
        raising would otherwise only surface as a server log).
        """

        background_tasks = extraction_context.get("background_tasks")
        user_id = extraction_context.get("user_id")

        if background_tasks is None or self.memory_service is None or not user_id:
            return

        background_tasks.add_task(
            self.memory_service.extract_and_store,
            user_id=user_id,
            question=extraction_context["question"],
            answer=answer,
            intent=extraction_context["intent"],
            source_chat_id=extraction_context.get("chat_id"),
            source_message_id=message_id,
            log_extra=extraction_context.get("log_extra"),
        )

    def _setup(self, chat_id: str, question: str, history: list[dict]):
        """
        Shared setup for both the streaming and non-streaming paths:
        persisting the user message and conversation summarization.
        Returns (recent_history, summary).
        """

        self.chat_service.add_user_message(chat_id=chat_id, content=question)

        return self.conversation_manager.prepare(chat_id, history)

    def _classify_and_select(self, question: str, recent_history: list[dict], log_extra: dict) -> tuple[IntentResult, str]:

        intent_result = classify(question, recent_history, llm_client=self.llm.client)

        logger.info(
            "intent_detected",
            extra={
                **log_extra,
                "intent": intent_result.intent.value,
                "confidence": intent_result.confidence,
                "confidence_level": confidence_level(intent_result.confidence),
                "reason": intent_result.reason,
            },
        )

        pipeline = select_pipeline(intent_result)

        logger.info("pipeline_selected", extra={**log_extra, "pipeline": pipeline})

        return intent_result, pipeline

    def _resolve_context(self, question: str, recent_history: list[dict], log_extra: dict):
        """
        Context resolution stage: turns a possibly context-dependent
        question into a standalone one for retrieval. Deterministic
        reference resolution (Phase 9 -- pronouns/ordinals/relational
        phrases against ConversationState) runs first and, when
        confident, resolves without any LLM call at all; a genuinely
        ambiguous reference short-circuits to a clarification question
        instead of a guess. Only when no explicit reference pattern is
        detected does this fall through to the existing
        QueryRewriter.resolve() (unchanged -- still the only path for
        implicit follow-ups with no reference word at all, and still
        free when there's no history at all).
        """

        state = build_conversation_state(recent_history)
        reference = self.reference_resolver.resolve(question, state)

        if reference.matched:

            if reference.needs_clarification:
                resolution = ContextResolution(
                    resolved_question=question,
                    is_follow_up=True,
                    referenced_topic=state.current_topic,
                    confidence=reference.confidence,
                    needs_clarification=True,
                    clarification_question=reference.clarification_question,
                )
            else:
                resolution = ContextResolution(
                    resolved_question=reference.resolved_text or question,
                    is_follow_up=True,
                    referenced_topic=state.current_topic,
                    confidence=reference.confidence,
                )

            logger.info(
                "context_resolved",
                extra={
                    **log_extra,
                    "is_follow_up": resolution.is_follow_up,
                    "referenced_topic": resolution.referenced_topic,
                    "confidence": resolution.confidence,
                    "reference_type": reference.reference_type,
                    "reference_confidence_bucket": confidence_bucket(reference.confidence),
                    "reference_candidates": len(reference.candidates),
                    "needs_clarification": resolution.needs_clarification,
                    "topic_transition": reference.topic_transition.value,
                    "resolution_source": "deterministic",
                },
            )

            return resolution

        resolution = self.retriever.query_rewriter.resolve(question, recent_history)

        logger.info(
            "context_resolved",
            extra={
                **log_extra,
                "is_follow_up": resolution.is_follow_up,
                "referenced_topic": resolution.referenced_topic,
                "confidence": resolution.confidence,
                "topic_transition": reference.topic_transition.value,
                "resolution_source": "llm" if recent_history else "none",
            },
        )

        return resolution

    def _retrieve_memories(
        self,
        user_id: str | None,
        question: str,
        log_extra: dict,
        request_id: str | None = None,
        budget: ToolCallBudget | None = None,
    ) -> MemoryContext:
        """
        Relevant memories about this user for the current question.
        Called only from the knowledge/comparison branch, right after
        context resolution -- the greeting/casual/calculation_fast
        shortcut pipelines return before reaching this line, which is
        what keeps them at zero added latency (a placement guarantee,
        not a special-case check).
        """

        if self.memory_service is None or self.tool_registry.get("memory_search") is None or not user_id:
            return MemoryContext()

        tool_result = self.tool_registry.execute(
            ToolRequest(
                tool_name="memory_search",
                arguments={"user_id": user_id, "query": question, "log_extra": log_extra},
                request_id=request_id,
                log_extra=log_extra,
            ),
            budget=budget,
        )

        if not tool_result.success or tool_result.result is None:
            return MemoryContext()

        return tool_result.result

    def _retrieve_personal(
        self,
        user_id: str | None,
        question: str,
        log_extra: dict,
        request_id: str | None = None,
        budget: ToolCallBudget | None = None,
    ) -> MailContext:
        """
        The user's own evidence relevant to the question -- synced email,
        CMS, student portal -- plus the public GUC website, merged under
        ONE character budget (MAIL_CONTEXT_MAX_CHARS) so extra sources
        never grow the prompt. The question is embedded once and the
        vector shared by both searches. Same placement as
        _retrieve_memories (knowledge/comparison branch only), so
        shortcut pipelines never pay for it. Never raises: a failed
        search just means no evidence from that source.
        """

        has_mail = self.mail_service is not None and self.tool_registry.get("mail_search") is not None
        has_guc = self.guc_service is not None and self.tool_registry.get("guc_search") is not None

        if not user_id or not (has_mail or has_guc):
            return MailContext()

        try:
            vector = list(self.retriever.embedding_model.embed_query(question))
        except Exception:
            vector = None

        def run(tool_name):
            tool_result = self.tool_registry.execute(
                ToolRequest(
                    tool_name=tool_name,
                    arguments={"user_id": user_id, "query": question, "query_vector": vector},
                    request_id=request_id,
                    log_extra=log_extra,
                ),
                budget=budget,
            )
            return tool_result.result if tool_result.success else None

        mail_hits = []
        if has_mail:
            mail = run("mail_search")
            mail_hits = mail.hits if mail is not None else []

        guc_hits, notes = [], []
        if has_guc:
            found = run("guc_search")
            if found:
                guc_hits, notes = found

        return merge_personal_evidence([mail_hits, guc_hits], MAIL_CONTEXT_MAX_CHARS, notes)

    def _insufficient_evidence(self, context: dict) -> bool:
        """
        A real, score-based "no reliable answer" gate (Section 19),
        distinct from the pre-existing `not documents` check above it:
        that check catches zero candidates, this one catches candidates
        that exist but are all noise (below MIN_RETRIEVAL_CONFIDENCE_SCORE).
        Uses the reranker's own rerank_score -- the same authoritative
        quality signal context_manager's MIN_EVIDENCE_SCORE already
        relies on -- not a separate, uncalibrated threshold.
        """

        evidence = context.get("resolved_evidence") or []

        if not evidence:
            return True

        best_score = max((document.get("rerank_score", 0.0) for document in evidence), default=0.0)

        return best_score < MIN_RETRIEVAL_CONFIDENCE_SCORE

    def _build_extra_instructions(
        self, summary, cautious_guidance=None, pipeline_guidance=None, memory_guidance=None, dialogue_guidance=None
    ):

        parts = []

        if summary:
            parts.append(f"CONVERSATION SUMMARY (earlier messages, condensed):\n{summary}")

        if memory_guidance:
            parts.append(memory_guidance)

        if dialogue_guidance:
            parts.append(dialogue_guidance)

        if pipeline_guidance:
            parts.append(pipeline_guidance)

        if cautious_guidance:
            parts.append(cautious_guidance)

        return "\n\n".join(parts) if parts else None

    def _calculation_fast_answer(
        self,
        question: str,
        request_id: str | None = None,
        log_extra: dict | None = None,
        budget: ToolCallBudget | None = None,
    ):
        """
        Deterministic calculation with no RAG and no LLM call --
        reachable only when classification confidence was HIGH (see
        select_pipeline). Returns (answer, sources) or None if the
        calculator can't actually evaluate the expression (e.g. it hits
        an edge case like a division by zero), so the caller can fall
        back to the normal knowledge pipeline instead of returning a
        broken result.
        """

        tool_result = self.tool_registry.execute(
            ToolRequest(
                tool_name="calculator",
                arguments={"text": question},
                request_id=request_id,
                log_extra=log_extra or {},
            ),
            budget=budget,
        )

        if not tool_result.success:
            return None

        answer = f"{tool_result.metadata.get('expression')} = {tool_result.result}"
        sources = [
            {
                "document": "Calculator",
                "page": None,
                "chunk_id": "calculator",
                "relevance": 1.0,
            }
        ]

        return answer, sources

    def process_message(
        self,
        chat_id: str,
        question: str,
        history: list[dict],
        request_id: str | None = None,
        user_id: str | None = None,
        background_tasks=None,
        analytics_sink: dict | None = None,
    ) -> dict:
        """Non-streaming pipeline. Returns the full structured result."""

        start = time.monotonic()
        stage_times = {}
        log_extra = {"request_id": request_id, "chat_id": chat_id}
        budget = ToolCallBudget()

        logger.info("request_received", extra={**log_extra, "question_length": len(question)})

        recent_history, summary = self._setup(chat_id, question, history)
        intent_result, pipeline = self._classify_and_select(question, recent_history, log_extra)

        extraction_context = {
            "background_tasks": background_tasks,
            "user_id": user_id,
            "question": question,
            "intent": intent_result.intent,
            "chat_id": chat_id,
            "log_extra": log_extra,
            "analytics_sink": analytics_sink,
            "budget": budget,
            "pipeline": pipeline,
        }

        self._record_analytics(extraction_context)

        if pipeline in (PIPELINE_GREETING, PIPELINE_CASUAL):
            canned = GREETING_RESPONSE if pipeline == PIPELINE_GREETING else CASUAL_RESPONSE
            try:
                answer = self.llm.generate_answer(
                    question=question, context="", history=recent_history,
                    extra_instructions=self._build_extra_instructions(summary, pipeline_guidance=SMALL_TALK_GUIDANCE),
                ).strip() or canned
            except Exception as error:
                logger.warning("small_talk_generation_failed", extra={**log_extra, "error_class": type(error).__name__})
                answer = canned
            return self._finish_shortcut(
                chat_id, answer, pipeline, intent_result, log_extra, start, extraction_context=extraction_context
            )

        if pipeline == PIPELINE_CALCULATION_FAST:

            fast_result = self._calculation_fast_answer(question, request_id=request_id, log_extra=log_extra, budget=budget)

            if fast_result is not None:
                answer, calc_sources = fast_result
                return self._finish_shortcut(
                    chat_id, answer, pipeline, intent_result, log_extra, start,
                    sources=calc_sources, extraction_context=extraction_context,
                )

            # Calculator couldn't evaluate it despite looking
            # confident (e.g. division by zero) -- fall back to the
            # safe, evidence-gathering pipeline instead of returning a
            # broken result.
            pipeline = PIPELINE_KNOWLEDGE
            extraction_context["pipeline"] = pipeline
            logger.info("pipeline_selected", extra={**log_extra, "pipeline": pipeline, "reason": "calculation_fallback"})

        resolution = self._resolve_context(question, recent_history, log_extra)

        if resolution.needs_clarification:

            result = self._save_and_finish(
                chat_id,
                resolution.clarification_question,
                sources=[],
                verification={"status": "SUPPORTED", "overlap": 1.0},
                confidence={"level": "HIGH"},
                extraction_context=extraction_context,
            )

            logger.info(
                "request_completed",
                extra={
                    **log_extra,
                    "pipeline": pipeline,
                    "intent": intent_result.intent.value,
                    "needs_clarification": True,
                    "total_ms": round((time.monotonic() - start) * 1000),
                },
            )

            return result

        memory_context = self._retrieve_memories(
            user_id, resolution.resolved_question, log_extra, request_id=request_id, budget=budget
        )
        mail_context = self._retrieve_personal(
            user_id, resolution.resolved_question, log_extra, request_id=request_id, budget=budget
        )

        logger.info("retrieval_started", extra=log_extra)
        retrieval_start = time.monotonic()

        try:
            documents, candidate_count, memory_context = self._gather_evidence(
                question, resolution, intent_result, pipeline, recent_history, memory_context,
                user_id, request_id, log_extra, budget, extraction_context=extraction_context,
            )
        except Exception as error:

            logger.error("request_failed", extra={**log_extra, "stage": "retrieval", "error": str(error)})

            return self._save_and_finish(chat_id, RETRIEVAL_FAILURE_ANSWER, extraction_context=extraction_context)

        stage_times["retrieval_ms"] = round((time.monotonic() - retrieval_start) * 1000)
        documents = _make_room_for_personal(documents, len(mail_context.context_text))

        logger.info(
            "retrieval_completed",
            extra={**log_extra, "candidates": candidate_count, "final_chunks": len(documents)},
        )

        self._record_analytics(extraction_context)

        general_mode = False
        context = build_context(documents) if documents else None

        if not mail_context.citations and (context is None or self._insufficient_evidence(context)):
            # Nothing usable in the GUC documents: answer anyway (general
            # knowledge, or a clearly labeled guess) instead of refusing.
            general_mode = True
            context = {"context_text": "", "evidence": [], "resolved_evidence": [], "conflicts": []}
            logger.info("general_mode", extra={**log_extra, "final_chunks": len(documents)})
        elif context is None:
            context = {"context_text": "", "evidence": [], "resolved_evidence": [], "conflicts": []}

        pipeline_guidance = COMPARISON_GUIDANCE if pipeline == PIPELINE_COMPARISON else None
        if general_mode:
            pipeline_guidance = _join_blocks(pipeline_guidance, NO_EVIDENCE_GUIDANCE)
        memory_guidance = _join_blocks(_build_memory_guidance(memory_context), _build_mail_guidance(mail_context))
        dialogue_guidance = select_dialogue_guidance(build_conversation_state(recent_history))
        base_instructions = self._build_extra_instructions(
            summary, pipeline_guidance=pipeline_guidance, memory_guidance=memory_guidance,
            dialogue_guidance=dialogue_guidance,
        )

        logger.info("generation_started", extra=log_extra)
        generation_start = time.monotonic()

        try:
            answer, verification_result = self._generate_with_verification(
                question, context["context_text"], recent_history, base_instructions, summary,
                pipeline_guidance, context["resolved_evidence"],
                _join_blocks(memory_context.context_text if memory_context else None, mail_context.context_text),
                memory_guidance, request_id, log_extra, resolution.resolved_question,
                verify=not general_mode,
            )
        except Exception as error:

            logger.error("request_failed", extra={**log_extra, "stage": "generation", "error": str(error)})

            return self._save_and_finish(chat_id, GENERATION_FAILURE_ANSWER, extraction_context=extraction_context)

        stage_times["generation_ms"] = round((time.monotonic() - generation_start) * 1000)

        if verification_result is None:
            verification_dict = dict(GENERAL_VERIFICATION)
            conf = {"level": "MEDIUM"}
        else:
            verification_dict = verification_result.legacy_dict()
            conf = {"level": verification_result.confidence}

        logger.info("generation_completed", extra={**log_extra, "verification": verification_dict["status"]})

        sources = build_citations(context["resolved_evidence"]) + mail_context.citations
        verification_dict, conf, sources = _treat_unsupported_as_general(verification_dict, conf, sources, mail_context)

        result = self._save_and_finish(
            chat_id, answer, sources=sources, verification=verification_dict, confidence=conf,
            extraction_context=extraction_context,
        )

        self.maybe_retitle(chat_id, question)

        logger.info(
            "request_completed",
            extra={
                **log_extra,
                "pipeline": pipeline,
                "intent": intent_result.intent.value,
                "candidates": candidate_count,
                "final_chunks": len(documents),
                "conflicts": len(context["conflicts"]),
                "verification": verification_dict["status"],
                "confidence": conf["level"],
                "recommended_action": verification_result.recommended_action.value if verification_result else "none",
                **stage_times,
                "total_ms": round((time.monotonic() - start) * 1000),
            },
        )

        return result

    def _finish_shortcut(self, chat_id, answer, pipeline, intent_result, log_extra, start, sources=None, extraction_context=None):
        """Persists and logs a shortcut-pipeline answer (greeting/casual/fast calculation) -- no retrieval, no LLM call."""

        result = self._save_and_finish(
            chat_id,
            answer,
            sources=sources or [],
            verification={"status": "SUPPORTED", "overlap": 1.0},
            confidence={"level": "HIGH"},
            extraction_context=extraction_context,
        )

        logger.info(
            "request_completed",
            extra={
                **log_extra,
                "pipeline": pipeline,
                "intent": intent_result.intent.value,
                "total_ms": round((time.monotonic() - start) * 1000),
            },
        )

        return result

    def _generate_with_verification(
        self, question, context_text, history, extra_instructions, summary, pipeline_guidance,
        documents=None, memory_text=None, memory_guidance=None, request_id=None, log_extra=None,
        verification_question=None, verify=True,
    ):
        """
        Generates the answer with exactly ONE model call, then (when there
        was GUC evidence to check against) runs the deterministic
        VerificationService to compute verification/confidence.

        Verification labels, it never replaces: an earlier version
        regenerated on REVISE and swapped a still-unverified answer for a
        fallback message. That cost a second model call (slower, and it
        burns the per-minute token limit) and replaced good answers --
        paraphrases, general knowledge, labeled guesses -- with "I couldn't
        verify that". Returns (answer, VerificationResult | None); None
        when verify=False (no GUC evidence was used).

        verification_question is the resolved standalone question, used
        only for the relevance check (a raw follow-up like "what about the
        second one?" shares no words with a correct answer).
        """

        log_extra = log_extra or {}

        answer = self.llm.generate_answer(
            question=question, context=context_text, history=history, extra_instructions=extra_instructions
        )

        if not verify:
            return answer, None

        verification_logger.info("verification_started", extra=log_extra)
        result = self.verification_service.verify(
            question=verification_question or question, answer=answer,
            evidence_documents=documents or [], memory_text=memory_text,
        )
        verification_logger.info(
            "verification_completed",
            extra={**log_extra, "recommended_action": result.recommended_action.value, "confidence": result.confidence, "issues": result.issues},
        )

        return answer, result

    def process_message_stream(
        self,
        chat_id: str,
        question: str,
        history: list[dict],
        request_id: str | None = None,
        user_id: str | None = None,
        background_tasks=None,
        analytics_sink: dict | None = None,
        reply_mode: str = "text",
    ):
        """
        Same pipeline as process_message(), but yields (event, data)
        tuples as the answer streams in, finishing with a "done" event
        carrying the same structured result process_message() returns.

        No regeneration-on-verification-failure here (unlike the
        non-streaming path): by the time verification could fail, the
        user has already seen the streamed tokens -- silently replacing
        them would be more confusing than useful. Verification and
        confidence are still computed and attached to the final result.
        """

        start = time.monotonic()
        voice_guidance = VOICE_REPLY_GUIDANCE if reply_mode == "voice" else None
        stage_times = {}
        log_extra = {"request_id": request_id, "chat_id": chat_id}
        budget = ToolCallBudget()

        logger.info("request_received", extra={**log_extra, "question_length": len(question)})

        recent_history, summary = self._setup(chat_id, question, history)
        intent_result, pipeline = self._classify_and_select(question, recent_history, log_extra)

        extraction_context = {
            "background_tasks": background_tasks,
            "user_id": user_id,
            "question": question,
            "intent": intent_result.intent,
            "chat_id": chat_id,
            "log_extra": log_extra,
            "analytics_sink": analytics_sink,
            "budget": budget,
            "pipeline": pipeline,
        }

        self._record_analytics(extraction_context)

        if pipeline in (PIPELINE_GREETING, PIPELINE_CASUAL):

            canned = GREETING_RESPONSE if pipeline == PIPELINE_GREETING else CASUAL_RESPONSE
            answer = ""
            try:
                for delta in stream_answer(
                    self.llm, question=question, context="", history=recent_history,
                    extra_instructions=self._build_extra_instructions(
                        summary, pipeline_guidance=_join_blocks(SMALL_TALK_GUIDANCE, voice_guidance)
                    ),
                ):
                    answer += delta
                    yield "token", delta
            except Exception as error:
                logger.warning("small_talk_generation_failed", extra={**log_extra, "error_class": type(error).__name__})
                if not answer:
                    answer = canned
                    yield "token", canned
            if not answer.strip():
                answer = canned
                yield "token", canned

            yield "done", self._finish_shortcut(
                chat_id, answer, pipeline, intent_result, log_extra, start, extraction_context=extraction_context
            )
            return

        if pipeline == PIPELINE_CALCULATION_FAST:

            fast_result = self._calculation_fast_answer(question, request_id=request_id, log_extra=log_extra, budget=budget)

            if fast_result is not None:
                answer, calc_sources = fast_result
                yield "token", answer
                yield "done", self._finish_shortcut(
                    chat_id, answer, pipeline, intent_result, log_extra, start,
                    sources=calc_sources, extraction_context=extraction_context,
                )
                return

            pipeline = PIPELINE_KNOWLEDGE
            extraction_context["pipeline"] = pipeline
            logger.info("pipeline_selected", extra={**log_extra, "pipeline": pipeline, "reason": "calculation_fallback"})

        resolution = self._resolve_context(question, recent_history, log_extra)

        if resolution.needs_clarification:

            yield "token", resolution.clarification_question

            result = self._save_and_finish(
                chat_id,
                resolution.clarification_question,
                sources=[],
                verification={"status": "SUPPORTED", "overlap": 1.0},
                confidence={"level": "HIGH"},
                extraction_context=extraction_context,
            )

            logger.info(
                "request_completed",
                extra={
                    **log_extra,
                    "pipeline": pipeline,
                    "intent": intent_result.intent.value,
                    "needs_clarification": True,
                    "total_ms": round((time.monotonic() - start) * 1000),
                },
            )

            yield "done", result
            return

        memory_context = self._retrieve_memories(
            user_id, resolution.resolved_question, log_extra, request_id=request_id, budget=budget
        )
        mail_context = self._retrieve_personal(
            user_id, resolution.resolved_question, log_extra, request_id=request_id, budget=budget
        )

        logger.info("retrieval_started", extra=log_extra)
        retrieval_start = time.monotonic()

        try:
            documents, candidate_count, memory_context = self._gather_evidence(
                question, resolution, intent_result, pipeline, recent_history, memory_context,
                user_id, request_id, log_extra, budget, extraction_context=extraction_context,
            )
        except Exception as error:

            logger.error("request_failed", extra={**log_extra, "stage": "retrieval", "error": str(error)})

            yield "token", RETRIEVAL_FAILURE_ANSWER
            yield "done", self._save_and_finish(chat_id, RETRIEVAL_FAILURE_ANSWER, extraction_context=extraction_context)
            return

        stage_times["retrieval_ms"] = round((time.monotonic() - retrieval_start) * 1000)
        documents = _make_room_for_personal(documents, len(mail_context.context_text))

        logger.info(
            "retrieval_completed",
            extra={**log_extra, "candidates": candidate_count, "final_chunks": len(documents)},
        )

        self._record_analytics(extraction_context)

        general_mode = False
        context = build_context(documents) if documents else None

        if not mail_context.citations and (context is None or self._insufficient_evidence(context)):
            # Nothing usable in the GUC documents: answer anyway (general
            # knowledge, or a clearly labeled guess) instead of refusing.
            general_mode = True
            context = {"context_text": "", "evidence": [], "resolved_evidence": [], "conflicts": []}
            logger.info("general_mode", extra={**log_extra, "final_chunks": len(documents)})
        elif context is None:
            context = {"context_text": "", "evidence": [], "resolved_evidence": [], "conflicts": []}

        pipeline_guidance = _join_blocks(
            COMPARISON_GUIDANCE if pipeline == PIPELINE_COMPARISON else None, voice_guidance
        )
        if general_mode:
            pipeline_guidance = _join_blocks(pipeline_guidance, NO_EVIDENCE_GUIDANCE)
        memory_guidance = _join_blocks(_build_memory_guidance(memory_context), _build_mail_guidance(mail_context))
        dialogue_guidance = select_dialogue_guidance(build_conversation_state(recent_history))
        extra_instructions = self._build_extra_instructions(
            summary, pipeline_guidance=pipeline_guidance, memory_guidance=memory_guidance,
            dialogue_guidance=dialogue_guidance,
        )

        full_answer = ""
        logger.info("generation_started", extra=log_extra)
        generation_start = time.monotonic()

        try:

            for delta in stream_answer(
                self.llm,
                question=question,
                context=context["context_text"],
                history=recent_history,
                extra_instructions=extra_instructions,
            ):

                full_answer += delta

                yield "token", delta

        except Exception as error:

            logger.error("request_failed", extra={**log_extra, "stage": "generation", "error": str(error)})

            yield "token", GENERATION_FAILURE_ANSWER
            yield "done", self._save_and_finish(chat_id, GENERATION_FAILURE_ANSWER, extraction_context=extraction_context)
            return

        stage_times["generation_ms"] = round((time.monotonic() - generation_start) * 1000)

        # No revision/fallback-swap here, unlike the non-streaming path:
        # the user has already seen these tokens, so silently replacing
        # them would be more confusing than useful. Verification still
        # runs (the richer VerificationService, not the bare legacy
        # verify()) purely to compute an honest confidence/logging signal
        # for the already-streamed answer.
        if general_mode:
            verification_dict = dict(GENERAL_VERIFICATION)
            conf = {"level": "MEDIUM"}
        else:
            verification_logger.info("verification_started", extra=log_extra)
            verification_result = self.verification_service.verify(
                question=resolution.resolved_question,
                answer=full_answer,
                evidence_documents=context["resolved_evidence"],
                memory_text=_join_blocks(memory_context.context_text if memory_context else None, mail_context.context_text),
            )
            verification_logger.info(
                "verification_completed",
                extra={**log_extra, "recommended_action": verification_result.recommended_action.value, "confidence": verification_result.confidence},
            )
            verification_dict = verification_result.legacy_dict()
            conf = {"level": verification_result.confidence}
        sources = build_citations(context["resolved_evidence"]) + mail_context.citations
        verification_dict, conf, sources = _treat_unsupported_as_general(verification_dict, conf, sources, mail_context)

        logger.info("generation_completed", extra={**log_extra, "verification": verification_dict["status"]})

        result = self._save_and_finish(
            chat_id, full_answer, sources=sources, verification=verification_dict, confidence=conf,
            extraction_context=extraction_context,
        )

        self.maybe_retitle(chat_id, question)

        logger.info(
            "request_completed",
            extra={
                **log_extra,
                "pipeline": pipeline,
                "intent": intent_result.intent.value,
                "candidates": candidate_count,
                "final_chunks": len(documents),
                "conflicts": len(context["conflicts"]),
                "verification": verification_dict["status"],
                "confidence": conf["level"],
                **stage_times,
                "total_ms": round((time.monotonic() - start) * 1000),
            },
        )

        yield "done", result
