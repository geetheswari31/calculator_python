"""Tests for the pycalc CLI."""

from __future__ import annotations

import io
import json

import pytest

from pycalc.cli import main


def test_cli_float_expression(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["2 + 3 * 4"])
    assert code == 0
    assert capsys.readouterr().out.strip() == "14"


def test_cli_decimal_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--decimal", "--json", "0.1 + 0.2"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["result"] == "0.3"
    assert payload["mode"] == "decimal"
    assert payload["precision"] == 28


def test_cli_precision_implies_decimal(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["-p", "10", "sqrt(2)"])
    assert code == 0
    assert capsys.readouterr().out.strip() == "1.414213562"


def test_cli_error_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["1 / 0"])
    assert code == 1
    assert "DIVISION_BY_ZERO" in capsys.readouterr().err


def test_cli_error_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--json", "1 / 0"])
    assert code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error"]["code"] == "DIVISION_BY_ZERO"


def test_cli_functions_list(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--functions", "--json"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert "sqrt" in data["float"]["functions"]
    assert "sqrt" in data["decimal"]["functions"]


def test_cli_stdin_pipe(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("2+2\n\n3*5\n"))
    code = main([])
    assert code == 0
    assert capsys.readouterr().out.strip().splitlines() == ["4", "15"]


def test_cli_functions_text(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--functions"])
    assert code == 0
    out = capsys.readouterr().out
    assert "float:" in out
    assert "decimal:" in out


def test_cli_repl_exit(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    class FakeTTY(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", FakeTTY())
    inputs = iter(["", "2 + 3", "quit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))
    code = main([])
    assert code == 0
    out = capsys.readouterr().out
    assert "pycalc" in out
    assert "5" in out
