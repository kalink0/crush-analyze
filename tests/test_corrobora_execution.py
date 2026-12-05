"""The Corrobora corroboration modules (crush_analyze/modules/corrobora_execution.py).

The mapping tests feed the modules Corrobora's own pinned output for its
synthetic reference case (``fixtures/corrobora/``, from Corrobora's
``tests/reference/case-1/expected-summary.json``, window 30 s), so they
run without Corrobora installed. The last test runs Corrobora for real
when it is installed.
"""

from __future__ import annotations

import copy
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from crush_analyze import runner
from crush_analyze.context import Context
from crush_analyze.modules import corrobora_execution as module

_FIXTURE = Path(__file__).parent / "fixtures" / "corrobora" / "reference-case-1-window-30.json"


@pytest.fixture
def document() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    return loaded


@pytest.fixture
def fake_corrobora(monkeypatch: pytest.MonkeyPatch, document: dict[str, Any]) -> dict[str, Any]:
    def fake(context: Context) -> dict[str, Any]:
        assert context.parameters["window"] == 30
        return document

    monkeypatch.setattr(module, "_corroborate", fake)
    return document


def _context(tmp_path: Path) -> Context:
    return Context(input_path=tmp_path, parameters={"window": 30})


def test_summary_one_row_per_program(tmp_path: Path, fake_corrobora: dict[str, Any]) -> None:
    result = module.run_summary(_context(tmp_path))

    assert result.status == "ok"
    assert result.warnings == []
    assert [column.key for column in result.columns] == [
        "program",
        "result",
        "agreeing_sources",
        "prefetch_time",
        "evtx_time",
        "registry_time",
        "explanation",
    ]
    assert [(row["program"], row["result"]) for row in result.rows] == [
        (finding["subject"], finding["status_label"]) for finding in fake_corrobora["findings"]
    ]
    powershell = next(row for row in result.rows if row["program"] == "powershell.exe")
    assert powershell["agreeing_sources"] == "Prefetch, EVTX, Registry"
    assert powershell["prefetch_time"] == "2026-09-20T14:06:00.030000Z"
    assert all(row["_row_status"] == "ok" for row in result.rows)


def test_summary_never_reports_tampering(tmp_path: Path, fake_corrobora: dict[str, Any]) -> None:
    del fake_corrobora
    for row in module.run_summary(_context(tmp_path)).rows:
        if row["result"] != "CORROBORATED":
            assert "does not establish deletion or anti-forensic activity" in row["explanation"]


def test_evidence_one_row_per_record(tmp_path: Path, fake_corrobora: dict[str, Any]) -> None:
    result = module.run_evidence(_context(tmp_path))

    records = sum(
        len(source["evidence"])
        for finding in fake_corrobora["findings"]
        for source in finding["sources"]
    )
    assert len(result.rows) == records
    agreeing = [row for row in result.rows if row["in_agreeing_group"]]
    # One record per agreeing source, never more.
    assert len({(row["program"], row["source"]) for row in agreeing}) == len(agreeing)
    assert {row["marks"] for row in result.rows} <= {"start", "exit"}


def test_failed_and_unexamined_sources_become_warnings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, document: dict[str, Any]
) -> None:
    broken = copy.deepcopy(document)
    broken["sources"][1]["failed"] = [{"path": "Security.evtx", "reason": "bad header"}]
    broken["sources"][2].update(examined=False, parsed=[])
    monkeypatch.setattr(module, "_corroborate", lambda context: broken)

    result = module.run_summary(_context(tmp_path))

    assert result.status == "partial"
    assert "EVTX: could not parse Security.evtx: bad header" in result.warnings
    assert "Registry: not examined (no file of this kind could be parsed)" in result.warnings


def test_runner_records_window(tmp_path: Path, fake_corrobora: dict[str, Any]) -> None:
    del fake_corrobora
    result = runner.run(module.SUMMARY, tmp_path, {"window": 30})
    assert result["run"]["parameters"] == {"window": 30}
    assert result["analyzer"]["platform"] == "windows"


def test_unsupported_format_version_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def other_format(case: Any, window: Any) -> dict[str, Any]:
        return {"format_version": 99}

    api = pytest.importorskip("corrobora.correlation.api")
    monkeypatch.setattr(api, "corroborate_case", other_format)

    result = runner.run(module.SUMMARY, tmp_path, {"window": 30})
    assert result["status"] == "error"
    assert "format_version 99" in result["error"]["message"]


def test_real_corrobora_on_empty_folder(tmp_path: Path) -> None:
    pytest.importorskip("corrobora.correlation.api")
    result = runner.run(module.SUMMARY, tmp_path, {"window": 30})
    assert result["status"] == "ok"
    assert result["rows"] == []
    assert "No program-execution evidence was found in the examined sources." in result["warnings"]


def test_corrobora_without_api_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A None entry in sys.modules makes the import fail, as with a
    # Corrobora older than its public API.
    monkeypatch.setitem(sys.modules, "corrobora.correlation.api", None)

    result = runner.run(module.SUMMARY, tmp_path, {"window": 30})
    assert result["status"] == "error"
    assert "has no corrobora.correlation.api" in result["error"]["message"]


def test_real_corrobora_window_reaches_corrobora(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = pytest.importorskip("corrobora.correlation.api")
    seen: list[Any] = []

    def spy(case: Any, window: Any) -> dict[str, Any]:
        seen.append((case, window))
        loaded: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        return loaded

    monkeypatch.setattr(api, "corroborate_case", spy)
    runner.run(module.SUMMARY, tmp_path, {"window": 45})
    assert seen == [(tmp_path, timedelta(seconds=45))]
