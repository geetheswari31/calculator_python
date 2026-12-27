"""pycalc: production-ready, safe AST-based calculator."""

from pycalc.engine import (
    CalculationResult,
    CalculatorEngine,
    EngineConfig,
    Mode,
    available_capabilities,
)
from pycalc.errors import (
    CalculatorError,
    DivisionByZeroError,
    ExpressionLimitError,
    ExpressionSyntaxError,
    MathDomainError,
    OverflowResultError,
    UnsupportedOperationError,
)

__version__ = "1.0.0"

__all__ = [
    "CalculationResult",
    "CalculatorEngine",
    "CalculatorError",
    "DivisionByZeroError",
    "EngineConfig",
    "ExpressionLimitError",
    "ExpressionSyntaxError",
    "MathDomainError",
    "Mode",
    "OverflowResultError",
    "UnsupportedOperationError",
    "__version__",
    "available_capabilities",
]
