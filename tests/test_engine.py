"""Unit tests for the pycalc AST calculator engine."""

from __future__ import annotations

import math

import pytest

from pycalc.engine import CalculatorEngine, EngineConfig
from pycalc.errors import (
    DivisionByZeroError,
    ExpressionLimitError,
    ExpressionSyntaxError,
    MathDomainError,
    OverflowResultError,
    UnsupportedOperationError,
)


@pytest.fixture
def engine() -> CalculatorEngine:
    return CalculatorEngine()


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("1 + 2", 3),
        ("2 + 3 * 4", 14),
        ("(2 + 3) * 4", 20),
        ("10 / 2", 5),
        ("10 / 4", 2.5),
        ("10 // 3", 3),
        ("10 % 3", 1),
        ("2 ** 10", 1024),
        ("-5 + +3", -2),
        ("sqrt(144)", 12),
        ("abs(-42)", 42),
        ("factorial(5)", 120),
        ("gcd(48, 18)", 6),
        ("lcm(4, 6)", 12),
        ("hypot(3, 4)", 5),
        ("min(3, -1, 7)", -1),
        ("max(3, -1, 7)", 7),
        ("pow(3, 4)", 81),
        ("log(100, 10)", 2),
        ("log10(1000)", 3),
        ("log2(1024)", 10),
        ("round(3.14159, 2)", 3.14),
        ("floor(3.9)", 3),
        ("ceil(3.1)", 4),
        ("trunc(-3.9)", -3),
        ("degrees(pi)", 180),
        ("radians(180)", math.pi),
    ],
)
def test_float_expressions(engine: CalculatorEngine, expr: str, expected: float) -> None:
    res = engine.evaluate(expr, mode="float")
    assert res.mode == "float"
    assert isinstance(res.result, (int, float))
    assert res.result == pytest.approx(expected)


def test_trig_and_constants(engine: CalculatorEngine) -> None:
    assert engine.evaluate("sin(pi / 2)").result == pytest.approx(1.0)
    assert engine.evaluate("cos(0)").result == pytest.approx(1.0)
    assert engine.evaluate("ln(e)").result == pytest.approx(1.0)
    assert engine.evaluate("tau / pi").result == pytest.approx(2.0)


def test_decimal_exact_arithmetic(engine: CalculatorEngine) -> None:
    res = engine.evaluate("0.1 + 0.2", mode="decimal")
    assert res.result == "0.3"
    assert res.formatted == "0.3"
    assert res.mode == "decimal"
    assert res.precision == 28


def test_decimal_custom_precision_and_functions(engine: CalculatorEngine) -> None:
    pi_res = engine.evaluate("pi", mode="decimal", precision=50)
    assert isinstance(pi_res.result, str)
    assert pi_res.result.startswith("3.1415926535897932384626433832795028841971693993751")
    assert engine.evaluate("sqrt(2)", mode="decimal", precision=10).formatted == "1.414213562"
    assert engine.evaluate("round(3.14159, 2)", mode="decimal").formatted == "3.14"
    assert engine.evaluate("floor(3.9)", mode="decimal").formatted == "3"
    assert engine.evaluate("ceil(3.1)", mode="decimal").formatted == "4"
    assert engine.evaluate("abs(-12.3400)", mode="decimal").formatted == "12.34"
    assert engine.evaluate("min(1.1, 0.9, 2)", mode="decimal").formatted == "0.9"
    assert engine.evaluate("max(1.1, 0.9, 2)", mode="decimal").formatted == "2"
    assert engine.evaluate("pow(1.1, 2)", mode="decimal").formatted == "1.21"
    assert engine.evaluate("ln(e)", mode="decimal").formatted == "1"
    assert engine.evaluate("log10(1000)", mode="decimal").formatted == "3"
    assert engine.evaluate("exp(0)", mode="decimal").formatted == "1"


def test_decimal_division_and_zero_formatting(engine: CalculatorEngine) -> None:
    assert engine.evaluate("100 - 100", mode="decimal").formatted == "0"
    assert engine.evaluate("100 + 0", mode="decimal").formatted == "100"
    assert engine.evaluate("10 // 3", mode="decimal").formatted == "3"
    assert engine.evaluate("10 % 3", mode="decimal").formatted == "1"


@pytest.mark.parametrize(
    "expr",
    [
        "1 / 0",
        "1 // 0",
        "1 % 0",
        "0 ** -1",
    ],
)
def test_division_by_zero_float_and_decimal(engine: CalculatorEngine, expr: str) -> None:
    with pytest.raises(DivisionByZeroError):
        engine.evaluate(expr, mode="float")
    with pytest.raises(DivisionByZeroError):
        engine.evaluate(expr, mode="decimal")


@pytest.mark.parametrize(
    ("expr", "mode"),
    [
        ("sqrt(-1)", "float"),
        ("sqrt(-1)", "decimal"),
        ("(-2) ** 0.5", "float"),
        ("(-2) ** 0.5", "decimal"),
        ("ln(0)", "decimal"),
        ("log10(-5)", "decimal"),
        ("factorial(-1)", "float"),
        ("factorial(2.5)", "float"),
        ("gcd(1.5, 3)", "float"),
        ("round(1.2, 1.5)", "decimal"),
    ],
)
def test_domain_errors(engine: CalculatorEngine, expr: str, mode: str) -> None:
    with pytest.raises(MathDomainError):
        engine.evaluate(expr, mode=mode)  # type: ignore[arg-type]


def test_syntax_and_argument_errors(engine: CalculatorEngine) -> None:
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate("")
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate("   ")
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate("1 + * 2")
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate("1\x002")
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate("abs(1, 2)")
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate("min()")


def test_overflow_errors() -> None:
    engine = CalculatorEngine(EngineConfig(max_exponent=5000))
    with pytest.raises(OverflowResultError):
        engine.evaluate("10 ** 4000")
    with pytest.raises(OverflowResultError):
        engine.evaluate("10.0 ** 400")
    with pytest.raises(OverflowResultError):
        engine.evaluate("10 ** 4000", mode="decimal")


def test_invalid_precision_and_mode(engine: CalculatorEngine) -> None:
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("1+1", mode="decimal", precision=0)
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("1+1", mode="decimal", precision=1000)
    with pytest.raises(UnsupportedOperationError):
        engine.evaluate("1+1", mode="complex")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("expr", "mode"),
    [
        ("abs()", "float"),
        ("factorial(1, 2)", "float"),
        ("log(1, 2, 3)", "float"),
        ("round(1, 2, 3)", "float"),
        ("pow(2)", "float"),
        ("max()", "float"),
        ("gcd()", "float"),
        ("lcm()", "float"),
        ("hypot()", "float"),
        ("abs()", "decimal"),
        ("sqrt()", "decimal"),
        ("exp()", "decimal"),
        ("ln()", "decimal"),
        ("log10()", "decimal"),
        ("floor()", "decimal"),
        ("ceil()", "decimal"),
        ("round()", "decimal"),
        ("pow(2)", "decimal"),
        ("min()", "decimal"),
        ("max()", "decimal"),
    ],
)
def test_function_arity_errors(engine: CalculatorEngine, expr: str, mode: str) -> None:
    with pytest.raises(ExpressionSyntaxError):
        engine.evaluate(expr, mode=mode)  # type: ignore[arg-type]


def test_decimal_additional_errors(engine: CalculatorEngine) -> None:
    assert engine.evaluate("round(3.7)", mode="decimal").formatted == "4"
    assert engine.evaluate("+5 - -2", mode="decimal").formatted == "7"
    assert engine.evaluate("10 ** 60", mode="decimal").formatted == "1E+60"
    with pytest.raises(UnsupportedOperationError):
        engine.evaluate("sin(1)", mode="decimal")
    with pytest.raises(UnsupportedOperationError):
        engine.evaluate("unknown_const", mode="decimal")
    with pytest.raises(ExpressionLimitError):
        engine.evaluate("round(1.2, 500)", mode="decimal")
