"""Domain exceptions for expression parsing and evaluation."""

from __future__ import annotations


class CalculatorError(Exception):
    """Base error for all calculator failures."""

    code: str = "CALCULATOR_ERROR"

    def __init__(self, message: str, *, position: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.position = position


class ExpressionSyntaxError(CalculatorError):
    """Raised when an expression cannot be parsed or is malformed."""

    code = "SYNTAX_ERROR"


class ExpressionLimitError(CalculatorError):
    """Raised when an expression exceeds configured safety limits."""

    code = "LIMIT_EXCEEDED"


class UnsupportedOperationError(CalculatorError):
    """Raised when an expression uses a disallowed syntax construct, name, or function."""

    code = "UNSUPPORTED_OPERATION"


class MathDomainError(CalculatorError):
    """Raised when an operation receives an invalid mathematical input."""

    code = "MATH_DOMAIN_ERROR"


class DivisionByZeroError(CalculatorError):
    """Raised when dividing or taking modulo by zero."""

    code = "DIVISION_BY_ZERO"


class OverflowResultError(CalculatorError):
    """Raised when a calculation overflows or yields a non-finite result."""

    code = "OVERFLOW"
