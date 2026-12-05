"""Windows artifact-consistency findings, from Corrobora's rules.

One module, ``corrobora_findings``: one row per finding from Corrobora's
correlation rules, which cross-check Windows artifacts against each other:

- Prefetch execution with no matching process-creation event (EVTX 4688 or
  Sysmon 1), using the Security log's audit policy changes (4719) to tell
  when process-creation auditing was on;
- registry Run-key persistence with no Prefetch execution;
- a Prefetch file whose name doesn't match its hash;
- gaps in EVTX record numbers;
- MFT timestomping indicators.

Corrobora (https://github.com/Gear-I/Corrobora) is an optional dependency:
the module is registered only when it is installed. It calls Corrobora's
public API, ``corrobora.correlation.api.analyze_case``, which returns the
documented JSON document of ``corrobora-case --analyze --format json``
(``report`` ``"rule_findings"``, ``format_version`` 1) as Python data, and
uses nothing else from Corrobora.

Findings describe what was compared and what was found. A missing artifact
is never reported as proof of deletion or tampering, and each finding asks
for examiner review where that applies.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from ..context import Context
from ..contract import Column
from ..module_types import ModuleInfo, ModuleResult

# Last path segment of every file Corrobora's rules read, so Crush copies
# only these out of a container: every event log, Prefetch file, registry
# hive Corrobora recognises, and raw $MFT files.
PATHS = [
    "*.pf",
    "*.evtx",
    "SYSTEM",
    "SOFTWARE",
    "SAM",
    "SECURITY",
    "DEFAULT",
    "NTUSER.DAT",
    "UsrClass.dat",
    "$MFT",
    "*_MFT",
]

_FORMAT_VERSION = 1
_REPORT = "rule_findings"

# What each artifact type is needed for, for the warning when none was found.
_NEEDED_FOR = {
    "evtx": "Prefetch vs EVTX and EVTX record gaps were not checked",
    "registry": "persistence without execution was not checked",
    "prefetch": "the Prefetch rules were not checked",
    "mft": "MFT timestomping was not checked",
}


def available() -> bool:
    """Whether Corrobora is installed."""
    return importlib.util.find_spec("corrobora") is not None


def _analyze(context: Context) -> dict[str, Any]:
    """Run Corrobora's rules on the input folder and return its JSON document.

    Raises:
        RuntimeError: If the installed Corrobora has no ``analyze_case``
            (it is older than 0.5.0) or returns another report
            or ``format_version``. Corrobora's own errors (a folder it
            can't load) propagate; the runner turns any of them into an
            ``error`` result.
    """
    try:
        # Optional dependency, imported only when the module actually runs.
        from corrobora.correlation.api import analyze_case  # type: ignore[import-untyped,import-not-found,unused-ignore]
    except ImportError:
        raise RuntimeError(
            "the installed Corrobora has no corrobora.correlation.api.analyze_case; "
            "install the version pinned in crush-analyze's 'corrobora' extra"
        ) from None

    document: dict[str, Any] = analyze_case(context.input_path)
    if document.get("report") != _REPORT or document.get("format_version") != _FORMAT_VERSION:
        raise RuntimeError(
            f"unsupported Corrobora JSON: report {document.get('report')!r}, "
            f"format_version {document.get('format_version')!r}"
        )
    return document


def _warnings(document: dict[str, Any]) -> tuple[list[str], str]:
    """Run-level warnings and status: rules that failed, artifacts not found."""
    warnings: list[str] = []
    status = "ok"
    for error in document["rule_errors"]:
        warnings.append(f"Rule {error['rule']} failed and was skipped: {error['error']}")
        status = "partial"
    for kind, needed_for in _NEEDED_FOR.items():
        if not document["artifacts"][kind]:
            warnings.append(f"No {kind.upper()} files found, so {needed_for}.")
    if not document["findings"]:
        warnings.append("No findings from the rules that ran.")
    return warnings, status


def run_findings(context: Context) -> ModuleResult:
    document = _analyze(context)
    warnings, status = _warnings(document)
    columns = [
        Column(key="severity", label="Severity", type="string"),
        Column(key="rule", label="Rule", type="string"),
        Column(key="category", label="Category", type="string"),
        Column(key="score", label="Score", type="int"),
        Column(key="description", label="Description", type="string"),
        Column(key="evidence", label="Evidence", type="string"),
        Column(key="source_files", label="Source files", type="string"),
    ]
    rows: list[dict[str, Any]] = [
        {
            "_row_status": "ok",
            "severity": finding["severity"].upper(),
            "rule": finding["rule"],
            "category": finding["category"],
            "score": finding["score"],
            "description": finding["description"],
            "evidence": "\n".join(finding["evidence"]),
            "source_files": "\n".join(finding["source_paths"]),
        }
        for finding in document["findings"]
    ]
    return ModuleResult(columns=columns, rows=rows, warnings=warnings, status=status)


FINDINGS = ModuleInfo(
    id="corrobora_findings",
    name="Artifact Consistency Findings (Corrobora)",
    module_version="1",
    run=run_findings,
    paths=PATHS,
    requires=["corrobora"],
    platform="windows",
)
