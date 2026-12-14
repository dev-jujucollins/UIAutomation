"""Validate and combine saved controller results for history and local reports."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from typing import Any

MAX_MANIFEST_BYTES = 20_000_000


def combined_outcomes(results: Iterable[dict[str, Any]]) -> dict[str, str]:
    """Let failure in any phase win, otherwise use the call or a skipped setup."""
    outcomes: dict[str, str] = {}
    for result in results:
        nodeid, phase, outcome = result["nodeid"], result["phase"], result["outcome"]
        if outcomes.get(nodeid) == "failed":
            continue
        if outcome == "failed" or phase == "call":
            outcomes[nodeid] = outcome
        elif outcome == "skipped" and nodeid not in outcomes:
            outcomes[nodeid] = "skipped"
    return outcomes


@dataclass
class Case:
    """One outcome per test with phase durations and evidence references."""

    outcome: str
    seconds: dict[str, float] = field(default_factory=dict)
    operations: dict[str, float] = field(default_factory=dict)
    failures: dict[str, list[str]] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)

    @property
    def total(self) -> float:
        return sum(self.seconds.values())


@dataclass
class RecordedRun:
    """Only fields needed for analysis. Do not propagate raw capability or log data."""

    folder: Path
    run_id: str
    finished: str
    runner: str
    kind: str
    device: str
    runtime: str
    display: str
    issue: str
    tests: dict[str, Case]


def _duration(value: Any) -> float:
    number = float(value)
    if not isfinite(number) or number < 0:
        raise ValueError("Invalid duration")
    return number


def collect_cases(results: list[dict[str, Any]]) -> dict[str, Case]:
    """Combine pytest phases once per full node ID, including distinct parameter sets."""
    if not isinstance(results, list):
        raise ValueError("Expected phase records")
    tests = {k: Case(v) for k, v in combined_outcomes(results).items()}
    for result in results:
        nodeid, phase = result["nodeid"], result["phase"]
        duration = _duration(result["duration_seconds"])
        if (
            not isinstance(nodeid, str)
            or phase not in {"setup", "call", "teardown"}
            or result["outcome"] not in {"passed", "failed", "skipped"}
        ):
            raise ValueError("Invalid phase record")
        if nodeid not in tests:
            continue
        test = tests[nodeid]
        test.seconds[phase] = test.seconds.get(phase, 0.0) + duration
        if isinstance(note := result.get("note"), str):
            test.notes[phase] = note
        if result["outcome"] == "failed":
            artifacts = result.get("artifacts")
            test.failures[phase] = (
                [p for p in artifacts if isinstance(p, str)] if isinstance(artifacts, list) else []
            )
        for name, value in result.get("operation_seconds", {}).items():
            key = f"{phase} · {name}"
            test.operations[key] = test.operations.get(key, 0.0) + _duration(value)
    return tests


def _read(path: Path) -> RecordedRun:
    if path.is_symlink() or path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("Invalid manifest")
    run = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(run["finished_at"], str)
        or not run["finished_at"]
        or run.get("worker") is not None
    ):
        raise ValueError("Expected a finished controller")
    if not isinstance(run["run_id"], str) or not run["run_id"]:
        raise ValueError("Missing run id")
    target = run["target"]
    options = run.get("options") or {}
    display = " / ".join(str(options[k]) for k in ("appearance", "content_size") if options.get(k))
    tests = collect_cases(run["results"])
    issue = run.get("infrastructure_error")
    if not issue and not tests and run.get("exit_status"):
        issue = "no_results"
    return RecordedRun(
        path.parent,
        run["run_id"],
        run["finished_at"],
        str(run.get("runner") or "pytest"),
        "unit" if run.get("integration") is False else str(target.get("kind") or "unknown"),
        str(target.get("device_name") or "unknown"),
        str(target.get("platform_version") or "unknown"),
        display,
        str(issue or ""),
        tests,
    )


def read_runs(root: Path, *, integration_only: bool = False) -> tuple[list[RecordedRun], int]:
    """Return unique completed runs in chronological order and the ignored file count."""
    runs: dict[str, RecordedRun] = {}
    ignored = 0
    for path in sorted(root.rglob("run.json")):
        try:
            record = _read(path)
            if record.run_id in runs:
                ignored += 1
                continue
            if integration_only:
                if record.kind == "unit":
                    continue
                record.tests = {
                    k: v for k, v in record.tests.items() if not k.startswith("tests/unit/")
                }
                if not record.tests and not record.issue:
                    continue
            runs[record.run_id] = record
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            ignored += 1
    return sorted(runs.values(), key=lambda r: (r.finished, r.run_id)), ignored
