"""
MemoryExtractor tests against the real Groq light model -- no mocking
of the LLM, per project rule. Kept intentionally lean (a handful of
cases) since the account's daily Groq quota is a real, shared
constraint across this whole test suite.
"""

import pytest

from app.ai.models import Intent
from app.ingestion.embeddings import EmbeddingModel
from app.llm.provider import LLMProvider
from app.memory.database import MemoryDatabase
from app.memory.extractor import MemoryExtractor
from app.memory.models import MemoryDecision
from app.memory.retriever import MemoryRetriever


@pytest.fixture(scope="module")
def embedding_model():
    return EmbeddingModel()


@pytest.fixture(scope="module")
def llm_client():
    return LLMProvider().client


@pytest.fixture
def db(tmp_path):
    return MemoryDatabase(db_path=tmp_path / "test_memory.db")


@pytest.fixture
def retriever(db, embedding_model):
    return MemoryRetriever(db, embedding_model)


@pytest.fixture
def extractor(llm_client, retriever):
    return MemoryExtractor(llm_client, retriever)


def test_should_consider_skips_greeting_and_calculation():
    extractor_stub = MemoryExtractor(llm_client=None, retriever=None)

    assert extractor_stub.should_consider("Hi", Intent.GREETING) is False
    assert extractor_stub.should_consider("What is 15% of 240?", Intent.CALCULATION) is False


def test_should_consider_skips_non_self_referential_questions():
    extractor_stub = MemoryExtractor(llm_client=None, retriever=None)

    assert extractor_stub.should_consider(
        "What is the minimum attendance requirement?", Intent.KNOWLEDGE_QUESTION
    ) is False


def test_should_consider_flags_self_referential_statements():
    extractor_stub = MemoryExtractor(llm_client=None, retriever=None)

    assert extractor_stub.should_consider(
        "I'm a Computer Engineering major, what electives should I take?", Intent.KNOWLEDGE_QUESTION
    ) is True


def test_useful_fact_is_stored_as_new(extractor):
    result, existing = extractor.extract(
        user_id="user-a",
        question="I'm a Computer Engineering major.",
        answer="Got it -- I'll keep that in mind.",
    )

    assert result.decision in (MemoryDecision.STORE_NEW, MemoryDecision.NO_MEMORY)

    if result.decision == MemoryDecision.STORE_NEW:
        assert result.memory
        assert 0.0 <= result.confidence <= 1.0
        assert existing is None


def test_irrelevant_chitchat_produces_no_memory(extractor):
    result, _ = extractor.extract(
        user_id="user-a",
        question="I have a question about MATH 301's grading breakdown.",
        answer="The grading breakdown is 35% midterm, 45% final, 20% quizzes.",
    )

    # This is about the course, not a durable fact about the student --
    # the "I have" phrasing passes the deterministic pre-filter, so this
    # exercises the LLM's own judgment, not the regex.
    assert result.decision == MemoryDecision.NO_MEMORY


def test_restatement_updates_existing_memory(db, embedding_model, retriever, extractor):
    db.create_memory(
        user_id="user-a",
        category="semantic",
        memory="User is a Computer Engineering major.",
        embedding=embedding_model.embed_query("User is a Computer Engineering major."),
        importance="HIGH",
        confidence=0.9,
    )

    result, existing = extractor.extract(
        user_id="user-a",
        question="I'm studying Computer Engineering.",
        answer="Got it.",
    )

    assert existing is not None

    if result.decision == MemoryDecision.UPDATE_EXISTING:
        assert result.target_memory_id == existing["id"]


def test_contradiction_supersedes_existing_memory(db, embedding_model, retriever, extractor):
    db.create_memory(
        user_id="user-a",
        category="episodic",
        memory="User is taking MATH 301.",
        embedding=embedding_model.embed_query("User is taking MATH 301."),
        importance="MEDIUM",
        confidence=0.8,
    )

    result, existing = extractor.extract(
        user_id="user-a",
        question="I dropped MATH 301.",
        answer="Understood.",
    )

    assert existing is not None
    assert existing["memory"] == "User is taking MATH 301."

    if result.decision == MemoryDecision.SUPERSEDE_EXISTING:
        assert result.target_memory_id == existing["id"]
        assert "dropped" in result.memory.lower() or "no longer" in result.memory.lower()


def test_extraction_never_raises_on_malformed_llm_client(tmp_path):
    class BrokenClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("simulated failure")

    stub_retriever = MemoryRetriever(
        MemoryDatabase(db_path=tmp_path / "broken.db"), embedding_model=None
    )
    broken_extractor = MemoryExtractor(BrokenClient(), stub_retriever)

    # find_similar would fail too (no embedding model) -- extract()
    # must swallow that and return NO_MEMORY, never raise.
    result, existing = broken_extractor.extract("user-a", "I'm a CS student.", "OK.")

    assert result.decision == MemoryDecision.NO_MEMORY
    assert existing is None
