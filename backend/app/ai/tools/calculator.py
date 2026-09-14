import ast
import operator
import re

from .base import Tool

# Only arithmetic -- no name/attribute/call nodes are ever allowed, so
# there's no path from "evaluate this expression" to arbitrary code
# execution. This is intentionally NOT Python's eval().
_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
_ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

# Matches a plausible arithmetic expression: digits, + - * / ( ) . %
# and whitespace. Percent is normalized to "/100 *" before parsing.
_EXPRESSION_RE = re.compile(r"[0-9+\-*/().%\s]{3,}")


def _safe_eval(node):

    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("Non-numeric constant")

    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        return _ALLOWED_BINOPS[type(node.op)](
            _safe_eval(node.left),
            _safe_eval(node.right),
        )

    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
        return _ALLOWED_UNARYOPS[type(node.op)](_safe_eval(node.operand))

    raise ValueError(f"Disallowed expression element: {type(node).__name__}")


def _is_identifier_suffix(text: str, match: re.Match) -> bool:
    """
    True when a matched candidate starts with an operator glued
    (no whitespace) directly onto a preceding letter -- e.g. the "-202"
    in "CSEN-202", or the "-301" in "MATH-301". That's the hyphen of a
    hyphenated identifier (a course code, a document version suffix, a
    room number...), never the start of arithmetic a user actually
    meant. General on purpose: it recognizes the *shape* ("letter
    directly followed by an operator-led numeric run"), not any
    specific prefix like "CSEN" -- so it equally covers "MATH-301",
    "PHYS-101", a future department code, etc.

    Genuine subtraction is never affected: "202 - 3" and "202-3" both
    start their matched run with a digit, not an operator, so this
    check never even applies to them. A real leading-negative
    expression ("what is -5 + 3?") is preceded by whitespace or the
    start of the string, not a bare letter, so it isn't excluded either.
    """

    candidate = match.group()
    start = match.start()

    if not candidate or candidate[0] not in "+-*/":
        return False

    if start == 0:
        return False

    return text[start - 1].isalpha()


def extract_expression(text: str) -> str | None:
    """
    Finds the longest plausible arithmetic expression substring in
    free text, e.g. "what is 30% of 1400" isn't directly evaluable,
    but "1400 * 30 / 100" is -- this function only extracts, it
    doesn't rewrite natural language into math. Callers that want
    "X% of Y" handled should pre-normalize before calling this.
    """

    matches = [
        match.group().strip()
        for match in _EXPRESSION_RE.finditer(text)
        if not _is_identifier_suffix(text, match)
    ]

    if not matches:
        return None

    candidate = max(matches, key=len)

    # Require at least one operator -- a bare number isn't "a
    # calculation".
    if not re.search(r"[+\-*/]", candidate):
        return None

    return candidate


def normalize_percent_of(text: str) -> str:
    """
    Rewrites the common "X% of Y" phrasing into a literal expression
    before extraction, since "%" alone in "30% of 1400" isn't valid
    Python syntax the way "1400 * 30 / 100" is.
    """

    match = re.search(
        r"([\d.]+)\s*%\s*of\s*([\d,]+\.?\d*)",
        text,
        re.IGNORECASE,
    )

    if not match:
        return text

    percent, base = match.groups()
    base = base.replace(",", "")

    return f"{base} * {percent} / 100"


def normalize_sqrt(text: str) -> str:
    """
    Rewrites "sqrt(N)" into "(N)**0.5" before extraction. Only accepts
    a bare number as the argument (not a nested expression) -- keeps
    the pattern simple and unambiguous rather than building a recursive
    parser for a rarely-needed case.
    """

    return re.sub(
        r"sqrt\s*\(\s*([\d.]+)\s*\)",
        r"(\1)**0.5",
        text,
        flags=re.IGNORECASE,
    )


def normalize_caret_power(text: str) -> str:
    """Rewrites "^" (a common informal power notation) into Python's "**"."""

    return text.replace("^", "**")


def normalize_math_notation(text: str) -> str:
    """
    Applies every supported notation rewrite (percent-of, sqrt, caret
    power) so the result is plain arithmetic extract_expression/AST can
    handle. Order doesn't matter -- the three patterns don't overlap.
    """

    text = normalize_percent_of(text)
    text = normalize_sqrt(text)
    text = normalize_caret_power(text)

    return text


_QUESTION_WRAPPER_RE = re.compile(
    r"^(what\s+is|what's|how\s+much\s+is|calculate|compute)\s*",
    re.IGNORECASE,
)


def is_confident_calculation(question: str) -> bool:
    """
    True only when the question is *essentially just* a calculation --
    not merely when a calculation-looking substring appears somewhere
    inside it. This distinction matters: "Is the CSEN 3+2 program still
    offered?" contains "3+2", but treating that as high-confidence
    arithmetic would be wrong -- "3+2" there is a program name, not a
    sum. "What is 15% of 240?" and "sqrt(144)", on the other hand, ARE
    essentially just the calculation.

    Used to decide whether calculation can skip retrieval/generation
    entirely (fast path); anything not high-confidence still gets the
    normal safe treatment -- full retrieval with the calculator's
    result added as one more piece of evidence, never a replacement.
    """

    if normalize_percent_of(question) != question:
        # A genuine "X% of Y" phrase essentially never appears as a
        # coincidental non-math phrase.
        return True

    normalized = normalize_caret_power(normalize_sqrt(question))
    stripped = _QUESTION_WRAPPER_RE.sub("", normalized.strip()).rstrip("?!. ").strip()
    expression = extract_expression(stripped)

    if expression is None:
        return False

    return expression.replace(" ", "") == stripped.replace(" ", "")


class CalculatorTool(Tool):

    name = "calculator"
    description = (
        "Evaluates a straightforward arithmetic expression found in "
        "the question (e.g. credit sums, percentages, fee totals). "
        "Does not handle word problems requiring multi-step reasoning."
    )
    citable = True  # its result is shown as a "Calculator" source, like a document

    def execute(self, **kwargs) -> dict:

        text = kwargs.get("text", "")

        normalized = normalize_math_notation(text)
        expression = extract_expression(normalized)

        if not expression:
            return {
                "success": False,
                "result": None,
                "error": "No arithmetic expression found.",
            }

        try:
            tree = ast.parse(expression, mode="eval")
            value = _safe_eval(tree)
        except (SyntaxError, ValueError, ZeroDivisionError, TypeError) as error:
            return {
                "success": False,
                "result": None,
                "error": str(error),
            }

        return {
            "success": True,
            "result": value,
            "error": None,
            "expression": expression,
        }
