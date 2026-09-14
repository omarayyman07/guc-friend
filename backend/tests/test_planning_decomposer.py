"""
Deterministic decomposition tests (no network) plus a controlled-fake
LLM client for the JSON-parsing/validation logic of the bounded LLM
fallback tier -- this tests the decomposer's own parsing/bounding code,
not a claim about real LLM decomposition quality (that's what
test_orchestrator_planning.py's real-stack test is for).
"""

from app.ai.planning.decomposer import decompose
from app.ai.planning.models import StepKind


def test_two_course_question_decomposes_deterministically():
    steps, source = decompose("Does failing CSEN 301 affect graduation for MATH 301 students?")

    assert source == "deterministic"
    kinds = [step.kind for step in steps]
    assert kinds.count(StepKind.RETRIEVAL) >= 2


def test_failure_keyword_shapes_the_retrieval_query():
    """
    Keyword detection is question-global, not per-clause (a documented,
    honest heuristic limitation -- see Known Limitations) -- "fail"
    anywhere in the question shapes every course step's query, since
    "fail" is checked before "withdr" for each course independently.
    """

    steps, _ = decompose("What happens if I fail CSEN 301 and withdraw from MATH 301?")

    queries = [step.input.get("query", "") for step in steps]
    assert all("failing" in query.lower() for query in queries)


def test_withdrawal_keyword_shapes_the_query_when_no_failure_keyword_present():
    steps, _ = decompose("What happens if I withdraw from MATH 301?")

    queries = [step.input.get("query", "") for step in steps]
    assert any("withdrawal" in query.lower() for query in queries)


def test_credit_keyword_adds_a_graduation_requirements_step():
    steps, _ = decompose("Can I graduate if I failed CSEN 301 and withdrew from MATH 301, with 6 credits left?")

    purposes = [step.purpose.lower() for step in steps]
    assert any("graduation" in purpose or "credit" in purpose for purpose in purposes)


def test_arithmetic_in_question_adds_a_calculation_step():
    """
    Calculator integration reuses the existing extract_expression() --
    it recognizes literal arithmetic notation ("90/120"), not open-ended
    natural language like "90 out of 120" (a real, documented scope
    limit shared with the pre-existing calculator fast path).
    """

    steps, _ = decompose("What is 90/120 as a percentage of my credits for MATH 301 and CSEN 202?")

    assert any(step.kind == StepKind.CALCULATION for step in steps)


def test_self_referential_question_adds_a_memory_step():
    steps, _ = decompose(
        "Based on what I told you before, can I graduate if I failed CSEN 301 and withdrew from MATH 301?"
    )

    memory_steps = [step for step in steps if step.kind == StepKind.MEMORY]
    assert len(memory_steps) == 1
    assert memory_steps[0].tool_name == "memory_search"


def test_single_course_question_does_not_produce_two_real_steps_deterministically():
    steps, source = decompose("What are the requirements for MATH 301?")

    real_steps = [step for step in steps if step.kind in (StepKind.RETRIEVAL, StepKind.CALCULATION)]
    assert len(real_steps) < 2
    # No LLM client given -> stays "deterministic" (possibly with <2 steps), never "llm".
    assert source == "deterministic"


def test_step_ids_are_unique_and_sequential():
    steps, _ = decompose("Does failing CSEN 301 affect graduation for MATH 301 students?")

    ids = [step.id for step in steps]
    assert len(ids) == len(set(ids))
    assert ids == [f"step_{i}" for i in range(1, len(ids) + 1)]


class _FakeChoice:
    def __init__(self, content):
        self.message = type("Message", (), {"content": content})()


class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


class _FakeCompletions:
    def __init__(self, content):
        self._content = content

    def create(self, **kwargs):
        return _FakeResponse(self._content)


class _FakeChat:
    def __init__(self, content):
        self.completions = _FakeCompletions(content)


class _FakeClient:
    def __init__(self, content):
        self.chat = _FakeChat(content)


def test_llm_fallback_used_when_deterministic_tier_is_insufficient():
    fake_client = _FakeClient(
        '{"sub_questions": ["What are the credit requirements to graduate?", '
        '"What happens academically if a student fails a core course?"]}'
    )

    steps, source = decompose("Can I still graduate this semester given my situation?", llm_client=fake_client)

    assert source == "llm"
    assert len(steps) == 2
    assert all(step.kind == StepKind.RETRIEVAL for step in steps)
    assert all(step.tool_name == "knowledge_search" for step in steps)


def test_llm_fallback_caps_at_the_configured_maximum(monkeypatch):
    import app.ai.planning.decomposer as decomposer_module

    monkeypatch.setattr(decomposer_module, "PLANNER_MAX_STEPS", 4)

    fake_client = _FakeClient(
        '{"sub_questions": ["Q1?", "Q2?", "Q3?", "Q4?", "Q5?"]}'
    )

    steps, source = decompose("A vague complex question with no entities at all?", llm_client=fake_client)

    assert source == "llm"
    assert len(steps) <= 2  # PLANNER_MAX_STEPS(4) - 2 (synthesis+verification reserved) = 2


def test_llm_fallback_malformed_json_never_raises():
    fake_client = _FakeClient("not valid json at all")

    steps, source = decompose("A vague complex question with no entities at all?", llm_client=fake_client)

    assert source == "none"
    assert steps == []


def test_no_llm_client_stays_deterministic_even_if_insufficient():
    steps, source = decompose("A vague complex question with no entities at all?", llm_client=None)

    assert source == "none"
    assert steps == []
