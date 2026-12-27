"""Safe, AST-based mathematical expression evaluator.

No ``eval()`` or ``exec()`` is used anywhere in this module. Only an explicit
whitelist of AST nodes, operators, constants, and mathematical functions is
permitted, with strict depth, node-count, length, and magnitude guardrails.
"""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable
from dataclasses import dataclass
from decimal import (
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from typing import Literal, cast

from pycalc.errors import (
    DivisionByZeroError,
    ExpressionLimitError,
    ExpressionSyntaxError,
    MathDomainError,
    OverflowResultError,
    UnsupportedOperationError,
)

Mode = Literal["float", "decimal"]

# 210+ decimal digits so constants stay accurate up to max_decimal_precision=200.
_DECIMAL_PI = (
    "3.14159265358979323846264338327950288419716939937510"
    "58209749445923078164062862089986280348253421170679"
    "82148086513282306647093844609550582231725359408128"
    "48111745028410270193852110555964462294895493038196"
    "44288109756659334461"
)
_DECIMAL_E = (
    "2.71828182845904523536028747135266249775724709369995"
    "95749669676277240766303535475945713821785251664274"
    "27466391932003059921817413596629043572900334295260"
    "59563073813232862794349076323382988075319525101901"
    "15738341879307021540"
)
_DECIMAL_TAU = (
    "6.28318530717958647692528676655900576839433879875021"
    "16419498891846156328125724179972560696506842341359"
    "64296173026564613294187689219101164463450718816256"
    "96223490056820540387704221111928924589790986076392"
    "88576219513318668922"
)

_MAX_INT_DIGITS = 1000
_MAX_INT_BITS = 3322  # ~1000 decimal digits
_MAX_ROUND_NDIGITS = 100
_MAX_DECIMAL_EXPONENT_EST = 1_000

_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_FLOAT_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}

_DECIMAL_CONSTANTS: dict[str, str] = {
    "pi": _DECIMAL_PI,
    "e": _DECIMAL_E,
    "tau": _DECIMAL_TAU,
}

_FLOAT_UNARY_FUNCTIONS: dict[str, Callable[[float], float]] = {
    "abs": abs,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
    "exp": math.exp,
    "ln": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "floor": lambda x: float(math.floor(x)),
    "ceil": lambda x: float(math.ceil(x)),
    "trunc": lambda x: float(math.trunc(x)),
    "degrees": math.degrees,
    "radians": math.radians,
}

FLOAT_FUNCTIONS: tuple[str, ...] = tuple(
    sorted(
        {
            *_FLOAT_UNARY_FUNCTIONS.keys(),
            "factorial",
            "log",
            "round",
            "min",
            "max",
            "pow",
            "gcd",
            "lcm",
            "hypot",
        }
    )
)

DECIMAL_FUNCTIONS: tuple[str, ...] = tuple(
    sorted(
        {
            "abs",
            "sqrt",
            "exp",
            "ln",
            "log10",
            "round",
            "floor",
            "ceil",
            "min",
            "max",
            "pow",
        }
    )
)


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """Safety limits for the calculator engine."""

    max_expression_length: int = 256
    max_ast_depth: int = 25
    max_ast_nodes: int = 100
    max_exponent: int = 1000
    max_factorial_input: int = 1000
    default_decimal_precision: int = 28
    max_decimal_precision: int = 100


@dataclass(frozen=True, slots=True)
class CalculationResult:
    """Structured result returned by :meth:`CalculatorEngine.evaluate`."""

    expression: str
    result: int | float | str
    formatted: str
    mode: Mode
    precision: int | None


def _format_float_number(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.12g}"


def _format_decimal(value: Decimal) -> str:
    if value.is_zero():
        return "0"
    normalized = value.normalize()
    sign, digits, exponent = normalized.as_tuple()
    if not isinstance(exponent, int):
        raise OverflowResultError("Result is not finite.")
    if exponent >= 0:
        total_digits = len(digits) + exponent
        if total_digits <= 50:
            text = "".join(str(d) for d in digits) + ("0" * exponent)
            return f"-{text}" if sign else text
        return format(normalized, "E")
    if exponent < -12 or len(digits) + exponent < -12:
        # Use fixed notation for readable precision numbers like 50-digit pi.
        if abs(exponent) <= 210 and len(digits) + abs(exponent) <= 220:
            return format(normalized, "f")
        return format(normalized, "E")
    return format(normalized, "f")


def _to_exact_int(value: int | float, name: str) -> int:
    if isinstance(value, int):
        return value
    if not math.isfinite(value) or not value.is_integer():
        raise MathDomainError(f"Function '{name}' requires integer arguments.")
    return int(value)


def _check_finite_number(value: int | float) -> int | float:
    if isinstance(value, float):
        if math.isnan(value):
            raise MathDomainError("Result is undefined (NaN).")
        if math.isinf(value):
            raise OverflowResultError("Result overflows floating-point range.")
        if value == 0.0:
            return 0.0
    elif abs(value).bit_length() > _MAX_INT_BITS:
        raise OverflowResultError(f"Integer result exceeds {_MAX_INT_DIGITS} digits.")
    return value


class CalculatorEngine:
    """Thread-safe, stateless AST expression evaluator."""

    def __init__(self, config: EngineConfig | None = None) -> None:
        self.config = config or EngineConfig()

    def evaluate(
        self,
        expression: str,
        *,
        mode: Mode = "float",
        precision: int | None = None,
    ) -> CalculationResult:
        """Parse and safely evaluate ``expression``.

        Args:
            expression: Mathematical expression string.
            mode: ``"float"`` for scientific math or ``"decimal"`` for exact arithmetic.
            precision: Significant digits for ``decimal`` mode. Ignored in ``float`` mode.
        """
        cleaned = self._normalize_input(expression)
        if mode not in ("float", "decimal"):
            raise UnsupportedOperationError(f"Unsupported calculation mode '{mode}'.")

        tree = self._parse_and_validate(cleaned)

        if mode == "decimal":
            active_precision = (
                self.config.default_decimal_precision if precision is None else precision
            )
            if not (1 <= active_precision <= self.config.max_decimal_precision):
                raise ExpressionLimitError(
                    f"Decimal precision must be between 1 and {self.config.max_decimal_precision}."
                )
            with localcontext() as ctx:
                ctx.prec = active_precision
                ctx.traps[Overflow] = True
                ctx.traps[DivisionByZero] = True
                ctx.traps[InvalidOperation] = True
                dec_result = self._eval_decimal(tree.body)
                dec_result = ctx.plus(dec_result)
                if not dec_result.is_finite():
                    raise OverflowResultError("Result is not finite.")
                formatted = _format_decimal(dec_result)
            return CalculationResult(
                expression=cleaned,
                result=formatted,
                formatted=formatted,
                mode="decimal",
                precision=active_precision,
            )

        value = _check_finite_number(self._eval_float(tree.body))
        if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
            normalized_value: int | float = int(value)
        else:
            normalized_value = value
        return CalculationResult(
            expression=cleaned,
            result=normalized_value,
            formatted=_format_float_number(normalized_value),
            mode="float",
            precision=None,
        )

    def _normalize_input(self, expression: str) -> str:
        if not isinstance(expression, str):
            raise ExpressionSyntaxError("Expression must be a string.")
        if "\x00" in expression:
            raise ExpressionSyntaxError("Expression must not contain null bytes.")
        cleaned = expression.strip()
        if not cleaned:
            raise ExpressionSyntaxError("Expression must not be empty.")
        if len(cleaned) > self.config.max_expression_length:
            raise ExpressionLimitError(
                f"Expression exceeds maximum length of {self.config.max_expression_length} "
                "characters."
            )
        paren_depth = 0
        for ch in cleaned:
            if ch == "(":
                paren_depth += 1
                if paren_depth > self.config.max_ast_depth:
                    raise ExpressionLimitError(
                        f"Expression nesting exceeds maximum depth of {self.config.max_ast_depth}."
                    )
            elif ch == ")" and paren_depth > 0:
                paren_depth -= 1
        return cleaned

    def _parse_and_validate(self, expression: str) -> ast.Expression:
        try:
            tree = ast.parse(expression, mode="eval")
        except RecursionError as exc:
            raise ExpressionLimitError(
                f"Expression nesting exceeds maximum depth of {self.config.max_ast_depth}."
            ) from exc
        except SyntaxError as exc:
            pos = exc.offset - 1 if exc.offset and exc.offset > 0 else None
            raise ExpressionSyntaxError(f"Invalid syntax: {exc.msg}.", position=pos) from exc

        node_count = 0

        def _visit(node: ast.AST, depth: int) -> None:
            nonlocal node_count
            node_count += 1
            if node_count > self.config.max_ast_nodes:
                raise ExpressionLimitError(
                    f"Expression exceeds maximum complexity of {self.config.max_ast_nodes} nodes."
                )
            if depth > self.config.max_ast_depth:
                raise ExpressionLimitError(
                    f"Expression nesting exceeds maximum depth of {self.config.max_ast_depth}."
                )

            if isinstance(node, ast.Constant):
                if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                    raise UnsupportedOperationError(
                        f"Unsupported literal type: {type(node.value).__name__}.",
                        position=getattr(node, "col_offset", None),
                    )
                if isinstance(node.value, float) and not math.isfinite(node.value):
                    raise MathDomainError("Non-finite numeric literal is not allowed.")
                if isinstance(node.value, int) and abs(node.value).bit_length() > _MAX_INT_BITS:
                    raise ExpressionLimitError(f"Integer literal exceeds {_MAX_INT_DIGITS} digits.")
                return

            if isinstance(node, ast.Name):
                return

            if isinstance(node, ast.UnaryOp):
                if type(node.op) not in _UNARY_OPS:
                    raise UnsupportedOperationError(
                        f"Unsupported unary operator: {type(node.op).__name__}.",
                        position=getattr(node, "col_offset", None),
                    )
                _visit(node.operand, depth + 1)
                return

            if isinstance(node, ast.BinOp):
                if type(node.op) not in _BINARY_OPS:
                    raise UnsupportedOperationError(
                        f"Unsupported binary operator: {type(node.op).__name__}.",
                        position=getattr(node, "col_offset", None),
                    )
                _visit(node.left, depth + 1)
                _visit(node.right, depth + 1)
                return

            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name):
                    raise UnsupportedOperationError(
                        "Only direct named function calls are allowed.",
                        position=getattr(node, "col_offset", None),
                    )
                if node.keywords:
                    raise UnsupportedOperationError(
                        "Keyword arguments are not supported.",
                        position=getattr(node, "col_offset", None),
                    )
                for arg in node.args:
                    if isinstance(arg, ast.Starred):
                        raise UnsupportedOperationError("Starred arguments are not supported.")
                    _visit(arg, depth + 1)
                return

            raise UnsupportedOperationError(
                f"Unsupported expression syntax: {type(node).__name__}.",
                position=getattr(node, "col_offset", None),
            )

        _visit(tree.body, depth=1)
        return tree

    def _eval_float(self, node: ast.expr) -> int | float:
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return value
            raise UnsupportedOperationError(f"Unsupported literal: {type(value).__name__}.")

        if isinstance(node, ast.Name):
            if node.id in _FLOAT_CONSTANTS:
                return _FLOAT_CONSTANTS[node.id]
            raise UnsupportedOperationError(
                f"Unknown identifier '{node.id}'.",
                position=getattr(node, "col_offset", None),
            )

        if isinstance(node, ast.UnaryOp):
            operand = self._eval_float(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            return _check_finite_number(-operand)

        if isinstance(node, ast.BinOp):
            left = self._eval_float(node.left)
            right = self._eval_float(node.right)
            return self._apply_float_binop(node.op, left, right)

        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            args = [self._eval_float(arg) for arg in node.args]
            return self._call_float_func(node.func.id, args)

        raise UnsupportedOperationError(f"Unsupported syntax node: {type(node).__name__}.")

    def _apply_float_binop(
        self,
        op: ast.operator,
        left: int | float,
        right: int | float,
    ) -> int | float:
        try:
            if isinstance(op, (ast.Div, ast.FloorDiv, ast.Mod)):
                if right == 0:
                    raise DivisionByZeroError("Division or modulo by zero.")
                if isinstance(op, ast.Div):
                    if isinstance(left, int) and isinstance(right, int) and left % right == 0:
                        return _check_finite_number(left // right)
                    return _check_finite_number(left / right)
                if isinstance(op, ast.FloorDiv):
                    return _check_finite_number(left // right)
                return _check_finite_number(left % right)

            if isinstance(op, ast.Pow):
                return self._safe_float_pow(left, right)

            if isinstance(op, ast.Mult):
                if (
                    isinstance(left, int)
                    and isinstance(right, int)
                    and left != 0
                    and right != 0
                    and abs(left).bit_length() + abs(right).bit_length() > _MAX_INT_BITS
                ):
                    raise OverflowResultError(f"Integer result exceeds {_MAX_INT_DIGITS} digits.")
                return _check_finite_number(left * right)

            if isinstance(op, ast.Add):
                return _check_finite_number(left + right)
            if isinstance(op, ast.Sub):
                return _check_finite_number(left - right)
        except ZeroDivisionError as exc:
            raise DivisionByZeroError("Division or modulo by zero.") from exc
        except OverflowError as exc:
            raise OverflowResultError("Result overflows floating-point range.") from exc
        except ValueError as exc:
            raise MathDomainError(str(exc)) from exc

        raise UnsupportedOperationError(f"Unsupported operator: {type(op).__name__}.")

    def _safe_float_pow(self, base: int | float, exp: int | float) -> int | float:
        if abs(exp) > self.config.max_exponent:
            raise ExpressionLimitError(
                f"Exponent magnitude exceeds maximum allowed value of {self.config.max_exponent}."
            )
        if base == 0 and exp < 0:
            raise DivisionByZeroError("Zero cannot be raised to a negative power.")
        if base < 0 and not (isinstance(exp, int) or exp.is_integer()):
            raise MathDomainError("Negative base cannot be raised to a fractional power.")

        if isinstance(base, int) and isinstance(exp, int) and exp >= 0:
            if abs(base) > 1 and exp * math.log10(abs(base)) > _MAX_INT_DIGITS:
                raise OverflowResultError(f"Integer power exceeds {_MAX_INT_DIGITS} digits.")
            return _check_finite_number(cast(int, base**exp))

        abs_base = abs(float(base))
        if abs_base > 1 and float(exp) * math.log10(abs_base) > 308:
            raise OverflowResultError("Result overflows floating-point range.")

        result = float(base) ** float(exp)
        return _check_finite_number(result)

    def _call_float_func(self, name: str, args: list[int | float]) -> int | float:
        try:
            if name in _FLOAT_UNARY_FUNCTIONS:
                if len(args) != 1:
                    raise ExpressionSyntaxError(f"Function '{name}' expects exactly 1 argument.")
                if name == "abs":
                    return _check_finite_number(abs(args[0]))
                return _check_finite_number(_FLOAT_UNARY_FUNCTIONS[name](float(args[0])))

            if name == "factorial":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'factorial' expects exactly 1 argument.")
                n = _to_exact_int(args[0], name)
                if n < 0:
                    raise MathDomainError("Factorial is not defined for negative numbers.")
                if n > self.config.max_factorial_input:
                    raise ExpressionLimitError(
                        f"Factorial input exceeds maximum of {self.config.max_factorial_input}."
                    )
                fact = math.factorial(n)
                return _check_finite_number(fact)

            if name == "log":
                if len(args) not in (1, 2):
                    raise ExpressionSyntaxError("Function 'log' expects 1 or 2 arguments.")
                if len(args) == 1:
                    return _check_finite_number(math.log(float(args[0])))
                return _check_finite_number(math.log(float(args[0]), float(args[1])))

            if name == "round":
                if len(args) not in (1, 2):
                    raise ExpressionSyntaxError("Function 'round' expects 1 or 2 arguments.")
                if len(args) == 1:
                    return _check_finite_number(round(args[0]))
                ndigits = _to_exact_int(args[1], name)
                if abs(ndigits) > _MAX_ROUND_NDIGITS:
                    raise ExpressionLimitError(
                        f"Rounding precision must be within +/-{_MAX_ROUND_NDIGITS}."
                    )
                return _check_finite_number(round(float(args[0]), ndigits))

            if name == "pow":
                if len(args) != 2:
                    raise ExpressionSyntaxError("Function 'pow' expects exactly 2 arguments.")
                return self._safe_float_pow(args[0], args[1])

            if name == "min":
                if not args:
                    raise ExpressionSyntaxError("Function 'min' expects at least 1 argument.")
                return _check_finite_number(min(args))

            if name == "max":
                if not args:
                    raise ExpressionSyntaxError("Function 'max' expects at least 1 argument.")
                return _check_finite_number(max(args))

            if name == "gcd":
                if not args:
                    raise ExpressionSyntaxError("Function 'gcd' expects at least 1 argument.")
                ints = [_to_exact_int(a, name) for a in args]
                return _check_finite_number(math.gcd(*ints))

            if name == "lcm":
                if not args:
                    raise ExpressionSyntaxError("Function 'lcm' expects at least 1 argument.")
                ints = [_to_exact_int(a, name) for a in args]
                result = math.lcm(*ints)
                return _check_finite_number(result)

            if name == "hypot":
                if not args:
                    raise ExpressionSyntaxError("Function 'hypot' expects at least 1 argument.")
                return _check_finite_number(math.hypot(*(float(a) for a in args)))
        except ZeroDivisionError as exc:
            raise DivisionByZeroError("Division by zero in function call.") from exc
        except OverflowError as exc:
            raise OverflowResultError("Result overflows floating-point range.") from exc
        except ValueError as exc:
            raise MathDomainError(str(exc)) from exc

        raise UnsupportedOperationError(f"Unsupported function '{name}'.")

    def _eval_decimal(self, node: ast.expr) -> Decimal:
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                # Convert via str to avoid binary float artifacts like 0.10000000000000000555...
                return Decimal(str(value))
            raise UnsupportedOperationError(f"Unsupported literal: {type(value).__name__}.")

        if isinstance(node, ast.Name):
            if node.id in _DECIMAL_CONSTANTS:
                return Decimal(_DECIMAL_CONSTANTS[node.id])
            raise UnsupportedOperationError(
                f"Unknown identifier '{node.id}'.",
                position=getattr(node, "col_offset", None),
            )

        if isinstance(node, ast.UnaryOp):
            operand = self._eval_decimal(node.operand)
            return +operand if isinstance(node.op, ast.UAdd) else -operand

        if isinstance(node, ast.BinOp):
            left = self._eval_decimal(node.left)
            right = self._eval_decimal(node.right)
            return self._apply_decimal_binop(node.op, left, right)

        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            args = [self._eval_decimal(arg) for arg in node.args]
            return self._call_decimal_func(node.func.id, args)

        raise UnsupportedOperationError(f"Unsupported syntax node: {type(node).__name__}.")

    def _apply_decimal_binop(
        self,
        op: ast.operator,
        left: Decimal,
        right: Decimal,
    ) -> Decimal:
        try:
            if isinstance(op, ast.Add):
                return left + right
            if isinstance(op, ast.Sub):
                return left - right
            if isinstance(op, ast.Mult):
                return left * right
            if isinstance(op, (ast.Div, ast.FloorDiv, ast.Mod)):
                if right.is_zero():
                    raise DivisionByZeroError("Division or modulo by zero.")
                if isinstance(op, ast.Div):
                    return left / right
                if isinstance(op, ast.FloorDiv):
                    return left // right
                return left % right
            if isinstance(op, ast.Pow):
                return self._safe_decimal_pow(left, right)
        except DivisionByZero as exc:
            raise DivisionByZeroError("Division or modulo by zero.") from exc
        except Overflow as exc:
            raise OverflowResultError("Decimal result overflows representable range.") from exc
        except InvalidOperation as exc:
            raise MathDomainError("Invalid decimal operation.") from exc

        raise UnsupportedOperationError(f"Unsupported operator: {type(op).__name__}.")

    def _safe_decimal_pow(self, base: Decimal, exp: Decimal) -> Decimal:
        if abs(exp) > self.config.max_exponent:
            raise ExpressionLimitError(
                f"Exponent magnitude exceeds maximum allowed value of {self.config.max_exponent}."
            )
        if base.is_zero() and exp < 0:
            raise DivisionByZeroError("Zero cannot be raised to a negative power.")
        if base < 0 and exp != exp.to_integral_value():
            raise MathDomainError("Negative base cannot be raised to a fractional power.")

        # Estimate resulting exponent magnitude to avoid expensive huge Decimal powers.
        if not base.is_zero() and not exp.is_zero():
            est_exp = abs(float(exp) * base.adjusted())
            if est_exp > _MAX_DECIMAL_EXPONENT_EST:
                raise OverflowResultError("Decimal power exceeds safe exponent limit.")

        return base**exp

    def _call_decimal_func(self, name: str, args: list[Decimal]) -> Decimal:
        try:
            if name == "abs":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'abs' expects exactly 1 argument.")
                return abs(args[0])
            if name == "sqrt":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'sqrt' expects exactly 1 argument.")
                if args[0] < 0:
                    raise MathDomainError("Square root is not defined for negative numbers.")
                return args[0].sqrt()
            if name == "exp":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'exp' expects exactly 1 argument.")
                if abs(args[0]) > self.config.max_exponent:
                    raise ExpressionLimitError(
                        f"exp() argument exceeds maximum magnitude of {self.config.max_exponent}."
                    )
                return args[0].exp()
            if name == "ln":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'ln' expects exactly 1 argument.")
                if args[0] <= 0:
                    raise MathDomainError("Logarithm is only defined for positive numbers.")
                return args[0].ln()
            if name == "log10":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'log10' expects exactly 1 argument.")
                if args[0] <= 0:
                    raise MathDomainError("Logarithm is only defined for positive numbers.")
                return args[0].log10()
            if name == "floor":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'floor' expects exactly 1 argument.")
                return Decimal(math.floor(args[0]))
            if name == "ceil":
                if len(args) != 1:
                    raise ExpressionSyntaxError("Function 'ceil' expects exactly 1 argument.")
                return Decimal(math.ceil(args[0]))
            if name == "round":
                if len(args) not in (1, 2):
                    raise ExpressionSyntaxError("Function 'round' expects 1 or 2 arguments.")
                if len(args) == 1:
                    return args[0].quantize(Decimal("1"))
                if args[1] != args[1].to_integral_value():
                    raise MathDomainError("Function 'round' ndigits must be an integer.")
                ndigits = int(args[1])
                if abs(ndigits) > _MAX_ROUND_NDIGITS:
                    raise ExpressionLimitError(
                        f"Rounding precision must be within +/-{_MAX_ROUND_NDIGITS}."
                    )
                quantum = Decimal(1).scaleb(-ndigits)
                return args[0].quantize(quantum)
            if name == "pow":
                if len(args) != 2:
                    raise ExpressionSyntaxError("Function 'pow' expects exactly 2 arguments.")
                return self._safe_decimal_pow(args[0], args[1])
            if name == "min":
                if not args:
                    raise ExpressionSyntaxError("Function 'min' expects at least 1 argument.")
                return min(args)
            if name == "max":
                if not args:
                    raise ExpressionSyntaxError("Function 'max' expects at least 1 argument.")
                return max(args)
        except DivisionByZero as exc:
            raise DivisionByZeroError("Division by zero in decimal function.") from exc
        except Overflow as exc:
            raise OverflowResultError("Decimal result overflows representable range.") from exc
        except InvalidOperation as exc:
            raise MathDomainError("Invalid decimal operation.") from exc

        raise UnsupportedOperationError(f"Unsupported function '{name}' in decimal mode.")


def available_capabilities() -> dict[str, dict[str, list[str]]]:
    """Return supported functions and constants per mode."""
    return {
        "float": {
            "constants": sorted(_FLOAT_CONSTANTS.keys()),
            "functions": list(FLOAT_FUNCTIONS),
        },
        "decimal": {
            "constants": sorted(_DECIMAL_CONSTANTS.keys()),
            "functions": list(DECIMAL_FUNCTIONS),
        },
    }
