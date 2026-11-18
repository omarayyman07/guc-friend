from collections.abc import Iterator

from ..config import LLM_MAX_TOKENS, LLM_MODEL, LLM_TEMPERATURE
from .provider import LLMProvider, build_messages, reasoning_kwargs


def stream_answer(
    provider: LLMProvider,
    question: str,
    context: str,
    history: list[dict] | None = None,
    extra_instructions: str | None = None,
) -> Iterator[str]:
    """
    Yields the answer as it's generated, token by token (well,
    delta-by-delta -- Groq's chunks aren't single tokens). Reuses the
    exact same prompt as the non-streaming path via build_messages().
    """

    messages = build_messages(question, context, history, extra_instructions)

    stream = provider.client.chat.completions.create(
        model=LLM_MODEL,
        messages=messages,
        temperature=LLM_TEMPERATURE,
        max_tokens=LLM_MAX_TOKENS,
        stream=True,
        **reasoning_kwargs(),
    )

    for chunk in stream:

        delta = chunk.choices[0].delta.content

        if delta:
            yield delta
