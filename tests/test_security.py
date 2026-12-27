"""Security and DoS guardrail tests for the AST calculator engine."""

from __future__ import annotations

import pytest

from pycalc.engine import CalculatorEngine, EngineConfig
from pycalc.errors import ExpressionLimitError, UnsupportedOperationError


@pytest.fixture
def engine() -> CalculatorEngine:
    return CalculatorEngine()


@pytest.mark.parametrize(
    "payload",
    [
        "__import__('os').system('id')",
        "open('/etc/passwd').read()",
        "eval('1+1')",
        "exec('import os')",
        "(lambda: 1)()",
        "[x for x in range(10)]",
        "{'a': 1}",
        "().__class__.__bases__[0].__subclasses__()",
        "f'{1+1}'",
        "1 if True else 0",
        "True + 1",
        "False",
        "None",
        "'hello'",
        "1j",
        "1 << 100",
        "1 & 2",
        "1 == 1",
        "abs(x=1)",
        "max(*[1, 2])",
        "unknown_func(1)",
        "secret_var",
    ],
)
def test_blocks_code_injection_and_disallowed_syntax(
    engine: CalculatorEngine, payload: str
) -> None:
    with pytest.raises(UnsupportedOperationError):
        engine.evaluate(payload)


def test_blocks_excessive_length() -> None:
    engine = CalculatorEngine(EngineConfig(max_expression_length=20))
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("1 + 1 + 1 + 1 + 1 + 1 + 1 + 1")


def test_blocks_excessive_nesting_depth() -> None:
    engine = CalculatorEngine(EngineConfig(max_ast_depth=5, max_expression_length=1000))
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("((((((1))))))")
    # Extremely deep nesting caught before Python RecursionError escapes.
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("(" * 300 + "1" + ")" * 300)


def test_blocks_excessive_ast_nodes() -> None:
    engine = CalculatorEngine(EngineConfig(max_ast_nodes=5))
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("1 + 2 + 3 + 4 + 5")


def test_blocks_exponent_and_factorial_bombs(engine: CalculatorEngine) -> None:
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("9 ** 9999999")
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("9 ** 9999999", mode="decimal")
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("factorial(10000)")
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("round(1.23, 500)")
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("exp(5000)", mode="decimal")


def test_blocks_huge_integer_literal(engine: CalculatorEngine) -> None:
    huge = "9" * 1001
    with pytest.raises(ExpressionLimitError):
        engine.evaluate(huge)
