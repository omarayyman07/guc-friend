from app.ai.tools.calculator import (
    CalculatorTool,
    extract_expression,
    is_confident_calculation,
    normalize_caret_power,
    normalize_percent_of,
    normalize_sqrt,
)


def test_extracts_simple_expression():
    assert extract_expression("What is 15 + 27?") == "15 + 27"


def test_bare_number_is_not_an_expression():
    assert extract_expression("Math 301") is None


def test_normalizes_percent_of_phrasing():
    normalized = normalize_percent_of("What is 30% of 1400 LE?")

    assert normalized == "1400 * 30 / 100"


def test_calculator_evaluates_percent_of():
    tool = CalculatorTool()

    result = tool.execute(text="What is 30% of 1400?")

    assert result["success"] is True
    assert result["result"] == 420.0


def test_calculator_evaluates_arithmetic():
    tool = CalculatorTool()

    result = tool.execute(text="How many credits total if I have 15+12+18?")

    assert result["success"] is True
    assert result["result"] == 45


def test_calculator_rejects_unsafe_input():
    tool = CalculatorTool()

    # No operator, no expression -- must not attempt to evaluate.
    result = tool.execute(text="Tell me about CSEN 401")

    assert result["success"] is False


def test_calculator_never_executes_arbitrary_code():
    tool = CalculatorTool()

    # A pure text/attribute-access attempt has no digits+operator
    # pattern for extract_expression to find, so it's rejected before
    # ever reaching ast evaluation.
    result = tool.execute(text="__import__('os').system('echo pwned')")

    assert result["success"] is False


def test_calculator_handles_division_by_zero_safely():
    tool = CalculatorTool()

    result = tool.execute(text="What is 5 / 0?")

    assert result["success"] is False
    assert result["error"] is not None


def test_calculator_evaluates_multiplication():
    tool = CalculatorTool()

    result = tool.execute(text="What is 25*17?")

    assert result["success"] is True
    assert result["result"] == 425


def test_normalize_sqrt():
    assert normalize_sqrt("sqrt(144)") == "(144)**0.5"
    assert normalize_sqrt("What is sqrt(144)?") == "What is (144)**0.5?"


def test_calculator_evaluates_sqrt():
    tool = CalculatorTool()

    result = tool.execute(text="What is sqrt(144)?")

    assert result["success"] is True
    assert result["result"] == 12.0


def test_normalize_caret_power():
    assert normalize_caret_power("2^10") == "2**10"


def test_calculator_evaluates_caret_power():
    tool = CalculatorTool()

    result = tool.execute(text="What is 2^10?")

    assert result["success"] is True
    assert result["result"] == 1024


def test_is_confident_calculation_for_clear_cases():
    assert is_confident_calculation("What is 15% of 240?") is True
    assert is_confident_calculation("25*17") is True
    assert is_confident_calculation("sqrt(144)") is True
    assert is_confident_calculation("2^10") is True
    assert is_confident_calculation("What is 2^10?") is True


def test_is_confident_calculation_for_ambiguous_cases():
    # A math-looking substring inside a much longer, non-mathematical
    # question (a GUC program name) must not be "confident".
    assert is_confident_calculation("Is the CSEN 3+2 program still offered?") is False
    # Naturally-phrased arithmetic wrapped in enough surrounding words
    # is a real calculation but not unambiguous enough for the no-RAG
    # fast path -- it still gets a correct answer via the safe fallback.
    assert is_confident_calculation("How many credits total if I have 15+12+18?") is False


def test_calculator_never_executes_arbitrary_code_even_when_wrapped_around_real_arithmetic():
    """
    "eval('2+2')" contains real arithmetic ("2+2") as a substring. The
    calculator is text pattern matching + a safe AST walker, not
    Python's eval() -- it may safely compute the embedded arithmetic,
    but it must never invoke the surrounding eval(...)/exec(...) call.
    """

    tool = CalculatorTool()
    result = tool.execute(text="eval('2+2')")

    if result["success"]:
        assert result["result"] == 4
    else:
        assert result["result"] is None


def test_calculator_rejects_import_and_system_calls():
    tool = CalculatorTool()

    for malicious in [
        "__import__('os').system('echo pwned')",
        "import os; os.system('rm -rf /')",
        "exec('import os')",
        "open('/etc/passwd').read()",
    ]:
        result = tool.execute(text=malicious)
        assert result["success"] is False
        assert result["result"] is None


def test_hyphenated_course_codes_are_not_extracted_as_arithmetic():
    """
    Regression test: a hyphen directly gluing a course code's letters to
    its number ("CSEN-202") used to be misread as unary-minus arithmetic
    ("-202"). General fix, not CSEN-specific -- covers any
    letters-hyphen-digits identifier shape.
    """

    for identifier in ["CSEN-202", "CSEN-202 course", "MATH-301", "PHYS-101 lab"]:
        assert extract_expression(identifier) is None


def test_course_codes_without_hyphens_were_already_unaffected():
    assert extract_expression("CSEN 202") is None
    assert extract_expression("MATH 301") is None


def test_genuine_subtraction_is_still_extracted():
    """The fix must not break real arithmetic that happens to use a hyphen as a minus sign."""

    assert extract_expression("202 - 3") == "202 - 3"
    assert extract_expression("202-3") == "202-3"
    assert extract_expression("what is -5 + 3?") == "-5 + 3"


def test_calculator_still_evaluates_genuine_subtraction():
    tool = CalculatorTool()

    result = tool.execute(text="What is 202 - 3?")

    assert result["success"] is True
    assert result["result"] == 199


def test_calculator_does_not_misfire_on_a_hyphenated_course_code():
    tool = CalculatorTool()

    result = tool.execute(text="CSEN-202")

    assert result["success"] is False
