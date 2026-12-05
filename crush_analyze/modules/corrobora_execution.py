"""Windows program-execution corroboration, from Corrobora.

Two modules over one Corrobora run:

- ``corrobora_execution``: one row per program, with Corrobora's result
  (Corroborated, Partially Corroborated, Needs Review), the sources that
  agree, the time each source shows, and the explanation.
- ``corrobora_execution_evidence``: one row per execution record behind
  those results (every Prefetch run time, 4688/Sysmon 1 event and BAM/DAM
  entry), marking the ones in each program's agreeing group.

Corrobora (https://github.com/Gear-I/Corrobora) is an optional
dependency: both modules are registered only when it is installed. They
call its public API, ``corrobora.correlation.api.corroborate_case``,
which returns the documented JSON document of ``corrobora-corroborate
--format json`` (``format_version`` 1) as Python data, and use nothing
else from Corrobora. It runs in-process, as Crush's frozen build has no
separate Python to start, and it doesn't print, exit, or configure
logging.

Corrobora needs a correlation window and deliberately has no default for
it, since there is no validated value; the analyst supplies it as the
``window`` parameter (see ``crush_analyze/parameters.py``), and the result
records it under ``run.parameters``.

Missing evidence is never reported as deletion or anti-forensic activity;
Corrobora's explanations say so.
"""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from typing import Any

from ..context import Context
from ..contract import Column
from ..module_types import ModuleInfo, ModuleResult
from ..parameters import Parameter

# Last path segment of every file Corrobora reads, so Crush copies only
# these out of a container. Corrobora examines Security and Sysmon logs
# (not every .evtx) and only SYSTEM hives (for BAM/DAM).
PATHS = ["*.pf", "Security.evtx", "*Sysmon*.evtx", "SYSTEM"]

WINDOW = Parameter(
    key="window",
    label="Correlation window (seconds)",
    type="int",
    description=(
        "Maximum spread between start times counted as agreeing. Required: there is "
        "no validated default, so the result records the value used."
    ),
    required=True,
    minimum=1,
)

_FORMAT_VERSION = 1

_TIME_LABELS = {
    "prefetch": "Prefetch (start)",
    "evtx": "EVTX 4688 / Sysmon 1 (start)",
    "registry": "BAM/DAM (exit)",
}


def available() -> bool:
    """Whether Corrobora is installed."""
    return importlib.util.find_spec("corrobora") is not None


def _corroborate(context: Context) -> dict[str, Any]:
    """Run Corrobora on the input folder and return its JSON document.

    Raises:
        RuntimeError: If the installed Corrobora has no public API (it is
            older than 0.4.0) or returns another
            ``format_version``. Corrobora's own errors (a folder it can't
            load) propagate; the runner turns any of them into an
            ``error`` result.
    """
    try:
        # Optional dependency, imported only when a module actually runs.
        from corrobora.correlation.api import corroborate_case  # type: ignore[import-untyped,import-not-found,unused-ignore]
    except ImportError:
        raise RuntimeError(
            "the installed Corrobora has no corrobora.correlation.api; "
            "install the version pinned in crush-analyze's 'corrobora' extra"
        ) from None

    window = timedelta(seconds=context.parameters["window"])
    document: dict[str, Any] = corroborate_case(context.input_path, window)
    version = document.get("format_version")
    if version != _FORMAT_VERSION:
        raise RuntimeError(f"unsupported Corrobora JSON format_version {version!r}")
    return document


def _warnings(document: dict[str, Any]) -> tuple[list[str], str]:
    """Run-level warnings and status from what Corrobora examined."""
    warnings: list[str] = []
    status = "ok"
    for source in document["sources"]:
        label = source["label"]
        if not source["examined"]:
            warnings.append(f"{label}: not examined (no file of this kind could be parsed)")
        for failed in source["failed"]:
            warnings.append(f"{label}: could not parse {failed['path']}: {failed['reason']}")
            status = "partial"
        if source["skipped_count"]:
            warnings.append(f"{label}: {source['skipped_count']} file(s) not examined")
    if not document["findings"]:
        warnings.append("No program-execution evidence was found in the examined sources.")
    return warnings, status


def _time(record: dict[str, Any] | None) -> str | None:
    """Corrobora's ISO 8601 UTC timestamp, written with ``Z`` as in contract v1."""
    if record is None or record["timestamp"] is None:
        return None
    stamp: str = record["timestamp"]
    return stamp[:-6] + "Z" if stamp.endswith("+00:00") else stamp


def _representative(source: dict[str, Any]) -> dict[str, Any] | None:
    index = source["representative_index"]
    if index is None:
        return None
    record: dict[str, Any] = source["evidence"][index]
    return record


def run_summary(context: Context) -> ModuleResult:
    document = _corroborate(context)
    warnings, status = _warnings(document)
    columns = [
        Column(key="program", label="Program", type="string"),
        Column(key="result", label="Result", type="string"),
        Column(key="agreeing_sources", label="Sources agreeing", type="string"),
        *(
            Column(key=f"{source['source']}_time", label=_TIME_LABELS.get(
                source["source"], source["label"]
            ), type="datetime")
            for source in document["sources"]
        ),
        Column(key="explanation", label="Explanation", type="string"),
    ]
    rows: list[dict[str, Any]] = []
    for finding in document["findings"]:
        by_source = {source["source"]: source for source in finding["sources"]}
        row: dict[str, Any] = {
            "_row_status": "ok",
            "program": finding["subject"],
            "result": finding["status_label"],
            "agreeing_sources": ", ".join(
                source["label"] for source in finding["sources"] if source["in_window"]
            )
            or "-",
        }
        for source in document["sources"]:
            observed = by_source.get(source["source"])
            row[f"{source['source']}_time"] = (
                None if observed is None else _time(_representative(observed))
            )
        row["explanation"] = " ".join(finding["explanation"])
        rows.append(row)
    return ModuleResult(columns=columns, rows=rows, warnings=warnings, status=status)


def run_evidence(context: Context) -> ModuleResult:
    document = _corroborate(context)
    warnings, status = _warnings(document)
    columns = [
        Column(key="program", label="Program", type="string"),
        Column(key="time", label="Time (UTC)", type="datetime"),
        Column(key="source", label="Source", type="string"),
        Column(key="marks", label="Marks", type="string"),
        Column(key="in_agreeing_group", label="In agreeing group", type="bool"),
        Column(key="timestamp_semantics", label="Timestamp records", type="string"),
        Column(key="source_file", label="Source file", type="string"),
        Column(key="record", label="Record", type="string"),
    ]
    rows: list[dict[str, Any]] = []
    for finding in document["findings"]:
        for source in finding["sources"]:
            for index, record in enumerate(source["evidence"]):
                rows.append(
                    {
                        "_row_status": "ok",
                        "program": finding["subject"],
                        "time": _time(record),
                        "source": source["label"],
                        "marks": {"process_start": "start", "process_end": "exit"}.get(
                            record["anchor"], record["anchor"]
                        ),
                        "in_agreeing_group": bool(
                            source["in_window"] and index == source["representative_index"]
                        ),
                        "timestamp_semantics": record["timestamp_semantics"],
                        "source_file": record["source_path"],
                        "record": record["record_ref"],
                    }
                )
    return ModuleResult(columns=columns, rows=rows, warnings=warnings, status=status)


SUMMARY = ModuleInfo(
    id="corrobora_execution",
    name="Program Execution Corroboration (Corrobora)",
    module_version="1",
    run=run_summary,
    paths=PATHS,
    requires=["corrobora"],
    platform="windows",
    parameters=[WINDOW],
)

EVIDENCE = ModuleInfo(
    id="corrobora_execution_evidence",
    name="Program Execution Evidence (Corrobora)",
    module_version="1",
    run=run_evidence,
    paths=PATHS,
    requires=["corrobora"],
    platform="windows",
    parameters=[WINDOW],
)
