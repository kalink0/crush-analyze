"""The Corrobora rule-findings module (crush_analyze/modules/corrobora_findings.py).

The mapping tests feed the module Corrobora's own pinned output for its
synthetic reference case (``fixtures/corrobora/reference-case-1-rules.json``,
from Corrobora's ``tests/reference/case-1/expected-rules.json``), so they
run without Corrobora installed. The last tests run Corrobora for real
when it is installed.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from crush_analyze import runner
from crush_analyze.context import Context
from crush_analyze.modules import corrobora_findings as module

_FIXTURE = Path(__file__).parent / "fixtures" / "corrobora" / "reference-case-1-rules.json"


@pytest.fixture
def document() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    return loaded


@pytest.fixture
def fake_corrobora(monkeypatch: pytest.MonkeyPatch, document: dict[str, Any]) -> dict[str, Any]:
    monkeypatch.setattr(module, "_analyze", lambda context: document)
    return document


def _context(tmp_path: Path) -> Context:
    return Context(input_path=tmp_path)


def test_one_row_per_finding(tmp_path: Path, fake_corrobora: dict[str, Any]) -> None:
    result = module.run_findings(_context(tmp_path))

    assert result.status == "ok"
    assert [column.key for column in result.columns] == [
        "severity",
        "rule",
        "category",
        "score",
        "description",
        "evidence",
        "source_files",
    ]
    assert [(row["severity"], row["rule"]) for row in result.rows] == [
        ("MEDIUM", "prefetch_execution_without_evtx"),
        ("INFO", "prefetch_execution_without_evtx"),
    ]
    medium, info = result.rows
    assert medium["source_files"] == "NET.EXE-8192A3B4.pf"
    assert medium["score"] == 45
    assert info["evidence"].splitlines()[0] == "Covered periods set from: Security Event ID 4719"
    assert all(row["_row_status"] == "ok" for row in result.rows)


def test_missing_artifact_types_become_warnings(
    tmp_path: Path, fake_corrobora: dict[str, Any]
) -> None:
    del fake_corrobora
    result = module.run_findings(_context(tmp_path))

    # The reference case has no $MFT.
    assert result.warnings == ["No MFT files found, so MFT timestomping was not checked."]


def test_failed_rule_makes_the_result_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, document: dict[str, Any]
) -> None:
    broken = copy.deepcopy(document)
    broken["rule_errors"] = [{"rule": "evtx_record_number_gap", "error": "boom"}]
    monkeypatch.setattr(module, "_analyze", lambda context: broken)

    result = module.run_findings(_context(tmp_path))

    assert result.status == "partial"
    assert "Rule evtx_record_number_gap failed and was skipped: boom" in result.warnings


def test_no_findings_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, document: dict[str, Any]
) -> None:
    empty = copy.deepcopy(document)
    empty["findings"] = []
    monkeypatch.setattr(module, "_analyze", lambda context: empty)

    result = module.run_findings(_context(tmp_path))

    assert result.rows == []
    assert "No findings from the rules that ran." in result.warnings


def test_runner_result(tmp_path: Path, fake_corrobora: dict[str, Any]) -> None:
    del fake_corrobora
    (tmp_path / "Security.evtx").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("x")

    result = runner.run(module.FINDINGS, tmp_path)

    assert result["status"] == "ok"
    assert result["analyzer"]["platform"] == "windows"
    # Only the files Corrobora reads are listed (and copied by Crush).
    assert result["run"]["source_files"] == ["Security.evtx"]


def test_other_report_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = pytest.importorskip("corrobora.correlation.api")
    if not hasattr(api, "analyze_case"):
        pytest.skip("installed Corrobora has no analyze_case")
    monkeypatch.setattr(api, "analyze_case", lambda case: {"format_version": 1})

    result = runner.run(module.FINDINGS, tmp_path)
    assert result["status"] == "error"
    assert "unsupported Corrobora JSON" in result["error"]["message"]


def test_real_corrobora_on_empty_folder(tmp_path: Path) -> None:
    api = pytest.importorskip("corrobora.correlation.api")
    if not hasattr(api, "analyze_case"):
        pytest.skip("installed Corrobora has no analyze_case")
    result = runner.run(module.FINDINGS, tmp_path)
    assert result["status"] == "ok"
    assert result["rows"] == []
    assert "No findings from the rules that ran." in result["warnings"]
