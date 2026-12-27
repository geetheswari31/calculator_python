"""Command-line interface for pycalc."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from pycalc import __version__
from pycalc.config import get_settings
from pycalc.engine import (
    CalculatorEngine,
    EngineConfig,
    Mode,
    available_capabilities,
)
from pycalc.errors import CalculatorError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pycalc",
        description="Safe AST-based calculator (scientific float & exact decimal).",
    )
    parser.add_argument(
        "expression",
        nargs="?",
        help="Expression to evaluate. Omit to read from stdin or launch interactive REPL.",
    )
    parser.add_argument(
        "-d",
        "--decimal",
        action="store_true",
        help="Use exact Decimal arithmetic mode.",
    )
    parser.add_argument(
        "-p",
        "--precision",
        type=int,
        default=None,
        help="Significant digits for decimal mode (implies --decimal).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit structured JSON output.",
    )
    parser.add_argument(
        "--functions",
        action="store_true",
        help="List supported functions and constants and exit.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _build_engine() -> CalculatorEngine:
    settings = get_settings()
    return CalculatorEngine(
        EngineConfig(
            max_expression_length=settings.max_expression_length,
            max_ast_depth=settings.max_ast_depth,
            max_ast_nodes=settings.max_ast_nodes,
            max_exponent=settings.max_exponent,
            max_factorial_input=settings.max_factorial_input,
            default_decimal_precision=settings.default_decimal_precision,
            max_decimal_precision=settings.max_decimal_precision,
        )
    )


def _eval_and_print(
    engine: CalculatorEngine,
    expr: str,
    *,
    mode: Mode,
    precision: int | None,
    as_json: bool,
) -> int:
    try:
        res = engine.evaluate(expr, mode=mode, precision=precision)
    except CalculatorError as exc:
        if as_json:
            print(
                json.dumps(
                    {"error": {"code": exc.code, "message": exc.message, "position": exc.position}}
                ),
                file=sys.stderr,
            )
        else:
            print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1

    if as_json:
        print(
            json.dumps(
                {
                    "expression": res.expression,
                    "result": res.result,
                    "formatted": res.formatted,
                    "mode": res.mode,
                    "precision": res.precision,
                }
            )
        )
    else:
        print(res.formatted)
    return 0


def _run_repl(engine: CalculatorEngine, *, mode: Mode, precision: int | None, as_json: bool) -> int:
    print(f"pycalc {__version__} ({mode} mode). Type 'quit' or Ctrl-D to exit.")
    while True:
        try:
            line = input("calc> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line.lower() in {"quit", "exit"}:
            return 0
        _eval_and_print(engine, line, mode=mode, precision=precision, as_json=as_json)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.functions:
        caps = available_capabilities()
        if args.as_json:
            print(json.dumps(caps, indent=2))
        else:
            for mode_name, info in caps.items():
                print(f"{mode_name}:")
                print(f"  constants: {', '.join(info['constants'])}")
                print(f"  functions: {', '.join(info['functions'])}")
        return 0

    mode: Mode = "decimal" if (args.decimal or args.precision is not None) else "float"
    engine = _build_engine()

    if args.expression is not None:
        return _eval_and_print(
            engine,
            args.expression,
            mode=mode,
            precision=args.precision,
            as_json=args.as_json,
        )

    if not sys.stdin.isatty():
        exit_code = 0
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            code = _eval_and_print(
                engine,
                line,
                mode=mode,
                precision=args.precision,
                as_json=args.as_json,
            )
            if code != 0:
                exit_code = code
        return exit_code

    return _run_repl(engine, mode=mode, precision=args.precision, as_json=args.as_json)


if __name__ == "__main__":
    sys.exit(main())
