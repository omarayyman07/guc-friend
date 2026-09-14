import json
import re

from groq import Groq

from ..ai.cache import LRUCache, make_key
from ..ai.models import ContextResolution
from ..config import GROQ_API_KEY, LLM_MODEL_LIGHT

_CODE_FENCE_RE = re.compile(r"^```(?:json)?|```$", re.MULTILINE)


class QueryRewriter:

    def __init__(self):

        if not GROQ_API_KEY:
            raise ValueError(
                "GROQ_API_KEY is not set in the .env file."
            )

        self.client = Groq(
            api_key=GROQ_API_KEY,
            timeout=30.0,
        )

        self._cache = LRUCache()

        print("Initializing query rewriter...")
        print("Query rewriter ready.")

    def _recent_history_text(self, history: list[dict]) -> str | None:

        recent_history = []

        for message in history[-8:]:

            role = message.get("role", "")
            content = message.get("content", "").strip()

            if role not in {"user", "assistant"}:
                continue

            if not content:
                continue

            recent_history.append(f"{role}: {content}")

        if not recent_history:
            return None

        return "\n".join(recent_history)

    def resolve(
        self,
        question: str,
        history: list[dict] | None = None,
    ) -> ContextResolution:
        """
        The single, structured entry point for turning a (possibly
        context-dependent) question into a standalone one. Returns
        whether the question was actually a follow-up, what topic it
        referred back to, and a confidence score -- not just a rewritten
        string. rewrite() below is a thin wrapper over this, so there is
        exactly one place this logic (and its cache) lives.
        """

        question = question.strip()

        if not question:
            return ContextResolution(resolved_question="", is_follow_up=False, confidence=1.0)

        history = history or []
        history_text = self._recent_history_text(history)

        if history_text is None:
            # Nothing to resolve against -- this can't be a follow-up.
            return ContextResolution(resolved_question=question, is_follow_up=False, confidence=1.0)

        cache_key = make_key("context_resolve", question, history_text)
        cached = self._cache.get(cache_key)

        if cached is not None:
            return cached

        prompt = f"""
You are the query rewriting component of GUC Friend,
a university knowledge-base search system.

The knowledge base can contain hundreds or thousands
of unrelated documents from many GUC departments,
courses, semesters, regulations, schedules,
announcements, exams, administrative documents,
and other sources.

Your task is to convert the student's CURRENT QUESTION
into one standalone search query, and to report whether
it was actually a follow-up question.

IMPORTANT RULES:

1. Preserve the student's actual intent.

2. If the current question is a follow-up, resolve
references using the conversation.

Examples:

"What about the second part?"
"What about the final?"
"How many are there?"
"What about the first one?"
"And the next one?"
"How many can I miss?"

3. If the student has changed subjects, do NOT carry
the previous subject into the new query, and treat it
as NOT a follow-up.

4. Keep important names, course codes, dates,
departments, document names, people, and other
specific terminology.

5. Do not answer the question.

6. Do not invent information.

7. Do not add facts that are not present in the
conversation.

8. The resolved question must be a concise standalone
search query.

CONVERSATION:

{history_text}

CURRENT QUESTION:

{question}

Respond with ONLY a JSON object in exactly this shape, no other text:
{{"resolved_question": "<standalone search query>", "is_follow_up": <true or false>, "referenced_topic": "<short phrase for what it refers back to, or null if not a follow-up>", "confidence": <number between 0 and 1>}}
"""

        try:

            response = self.client.chat.completions.create(
                model=LLM_MODEL_LIGHT,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Resolve university search queries accurately. "
                            "Respond with only valid JSON."
                        ),
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                temperature=0,
                response_format={"type": "json_object"},
            )

            raw = _CODE_FENCE_RE.sub("", response.choices[0].message.content.strip()).strip()
            data = json.loads(raw)

            resolved_question = str(data.get("resolved_question") or "").strip() or question
            is_follow_up = bool(data.get("is_follow_up", False))
            referenced_topic = data.get("referenced_topic") or None
            confidence = max(0.0, min(1.0, float(data.get("confidence", 0.6))))

            result = ContextResolution(
                resolved_question=resolved_question,
                is_follow_up=is_follow_up,
                referenced_topic=referenced_topic,
                confidence=confidence,
            )

            self._cache.set(cache_key, result)

            return result

        except Exception as error:

            print(f"Context resolution failed: {error}")

            # Fail safe: use the original question, unchanged. Never
            # crash the request over a rewriting failure.
            return ContextResolution(resolved_question=question, is_follow_up=False, confidence=0.0)

    def rewrite(
        self,
        question: str,
        history: list[dict] | None = None,
    ) -> str:
        """Thin wrapper over resolve() for callers that only need the search query string."""

        return self.resolve(question, history).resolved_question
