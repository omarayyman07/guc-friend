from .cache import LRUCache, make_key
from ..config import (
    LLM_MODEL_LIGHT,
    RECENT_MESSAGES_KEPT_VERBATIM,
    SUMMARIZE_AFTER_MESSAGES,
)
from ..observability.logging import get_logger

logger = get_logger("conversation_manager")

SUMMARY_PROMPT_TEMPLATE = """
Summarize the following part of a conversation between a GUC student
and an AI assistant, in a compact form that preserves what matters for
answering future follow-up questions.

Format exactly like this:

Topic: <main subject(s) discussed>
Key facts:
- <important fact or answer given>
- <important fact or answer given>

Keep it under 120 words. Do not add any information that wasn't
actually said in the conversation below.

CONVERSATION TO SUMMARIZE:

{conversation_text}

SUMMARY:
"""


class ConversationManager:
    """
    Keeps the LLM's context bounded as a conversation grows: recent
    messages are sent verbatim, older ones are compacted into a short
    summary instead of being sent in full (or silently dropped).

    Summaries are cached per (chat_id, older-messages-content) so a
    chat that hasn't grown past its last summarized point doesn't
    trigger a repeat LLM call -- this is intentionally cheap: no
    summarization happens at all for conversations under the
    threshold, which covers the large majority of real usage.
    """

    def __init__(self, llm_client):
        self._client = llm_client
        self._cache = LRUCache()

    def prepare(
        self,
        chat_id: str,
        history: list[dict],
    ) -> tuple[list[dict], str | None]:
        """
        Returns (recent_messages, summary_or_none). recent_messages is
        what retrieval/query-rewriting should keep using unchanged;
        summary (when present) should be added to the generation
        prompt as extra context about the earlier conversation.
        """

        if len(history) <= SUMMARIZE_AFTER_MESSAGES:
            return history, None

        split_point = len(history) - RECENT_MESSAGES_KEPT_VERBATIM
        older = history[:split_point]
        recent = history[split_point:]

        if not older:
            return recent, None

        conversation_text = "\n".join(
            f"{message.get('role', '?')}: {message.get('content', '')}"
            for message in older
        )

        cache_key = make_key("summary", chat_id, conversation_text)
        cached = self._cache.get(cache_key)

        if cached is not None:
            return recent, cached

        try:
            summary = self._summarize(conversation_text)
            self._cache.set(cache_key, summary)

            logger.info(
                "conversation_summarized",
                extra={"chat_id": chat_id, "older_messages": len(older)},
            )

            return recent, summary
        except Exception as error:
            logger.error(
                "summarization_failed",
                extra={"chat_id": chat_id, "error": str(error)},
            )
            # Fail safe: just use the recent messages, no summary.
            # Lossy, but never crashes the request over this.
            return recent, None

    def _summarize(self, conversation_text: str) -> str:

        response = self._client.chat.completions.create(
            model=LLM_MODEL_LIGHT,
            messages=[
                {
                    "role": "system",
                    "content": "Summarize conversations concisely and factually.",
                },
                {
                    "role": "user",
                    "content": SUMMARY_PROMPT_TEMPLATE.format(
                        conversation_text=conversation_text
                    ),
                },
            ],
            temperature=0,
            max_tokens=250,
        )

        return response.choices[0].message.content.strip()
