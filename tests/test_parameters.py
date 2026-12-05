"""Module parameters (see crush_analyze/parameters.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from crush_analyze import cli, runner
from crush_analyze.context import Context
from crush_analyze.contract import Column
from crush_analyze.module_types import ModuleInfo, ModuleResult
from crush_analyze.parameters import Parameter, ParameterError, parse_parameters

WINDOW = Parameter(key="window", label="Window (s)", type="int", required=True, minimum=1)
LABEL = Parameter(key="label", label="Label", type="string", default="none")
STRICT = Parameter(key="strict", label="Strict", type="bool")


def test_values_are_typed_and_in_declaration_order() -> None:
    values = parse_parameters([WINDOW, LABEL, STRICT], ["strict=yes", "window=30"])
    assert values == {"window": 30, "label": "none", "strict": True}
    assert list(values) == ["window", "label", "strict"]


def test_optional_without_default_is_left_out() -> None:
    assert parse_parameters([WINDOW, STRICT], ["window=5"]) == {"window": 5}


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "missing required parameter 'window'"),
        (["window=abc"], "must be int"),
        (["window=0"], "must be at least 1"),
        (["window"], "must be KEY=VALUE"),
        (["window=1", "window=2"], "more than once"),
        (["window=1", "other=2"], "unknown parameter 'other'"),
        (["window=1", "strict=maybe"], "must be bool"),
    ],
)
def test_invalid_parameters(raw: list[str], message: str) -> None:
    with pytest.raises(ParameterError, match=message):
        parse_parameters([WINDOW, LABEL, STRICT], raw)


def _echo(context: Context) -> ModuleResult:
    return ModuleResult(
        columns=[Column(key="window", label="Window", type="int")],
        rows=[{"_row_status": "ok", "window": context.parameters["window"]}],
    )


_ECHO = ModuleInfo(id="echo", name="Echo", module_version="1", run=_echo, parameters=[WINDOW])


def test_runner_passes_parameters_and_records_them(tmp_path: Path) -> None:
    result = runner.run(_ECHO, tmp_path, {"window": 30})
    assert result["rows"][0]["window"] == 30
    assert result["run"]["parameters"] == {"window": 30}


def test_result_without_parameters_records_empty_mapping(tmp_path: Path) -> None:
    stub = ModuleInfo(id="s", name="S", module_version="1", run=_echo_none)
    assert runner.run(stub, tmp_path)["run"]["parameters"] == {}


def _echo_none(context: Context) -> ModuleResult:
    del context
    return ModuleResult(columns=[], rows=[])


def _patch_module(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get_module(module_id: str) -> Any:
        assert module_id == "echo"
        return _ECHO

    monkeypatch.setattr(cli, "get_module", fake_get_module)


def test_cli_param(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_module(monkeypatch)
    output = tmp_path / "out.json"
    args = ["run", "--module", "echo", "--input", str(tmp_path), "--output", str(output)]

    assert cli.main([*args, "--param", "window=30"]) == 0
    assert json.loads(output.read_text())["run"]["parameters"] == {"window": 30}


def test_cli_bad_param_exits_two_without_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_module(monkeypatch)
    output = tmp_path / "out.json"
    args = ["run", "--module", "echo", "--input", str(tmp_path), "--output", str(output)]

    assert cli.main(args) == 2
    assert not output.exists()
    assert "missing required parameter 'window'" in capsys.readouterr().err


def test_list_modules_includes_parameters(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["list-modules"]) == 0
    modules = json.loads(capsys.readouterr().out)
    assert all(module["parameters"] == [] for module in modules if module["id"] == "stub")
