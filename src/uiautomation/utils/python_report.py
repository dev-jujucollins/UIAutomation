"""Adapt a pytest controller manifest for the shared email and results page."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .email_reporting import summary_status
from .html_report import MAX_EMBEDDED_SCREENSHOT_BYTES, Report, Result
from .records import Case, collect_cases
from .selection import apps_of_test, describe


def _screenshot(root: Path, case: Case, remaining: int) -> bytes | None:
    """Read at most one bounded PNG from this invocation's failure folders."""
    limit = min(remaining, MAX_EMBEDDED_SCREENSHOT_BYTES)
    if limit <= 0:
        return None
    for folders in case.failures.values():
        for folder in folders:
            path = Path(folder) / "screen.png"
            try:
                if not path.resolve().is_relative_to(root) or not path.is_file():
                    continue
                with path.open("rb") as stream:
                    image = stream.read(limit + 1)
                if len(image) <= limit and image.startswith(b"\x89PNG\r\n\x1a\n"):
                    return image
            except (OSError, RuntimeError, ValueError):
                continue
    return None


def _results(manifest: dict[str, Any], root: Path, image_budget: int) -> list[Result]:
    """Use full IDs for aggregation, then omit parameters, logs and tracebacks."""
    results = manifest.get("results", [])
    cases = collect_cases(results)
    # Parallel cases may finish out of order. Assign labels by their first recorded phase.
    ordered = dict.fromkeys(row["nodeid"] for row in results if row["nodeid"] in cases)
    totals = Counter(nodeid.partition("[")[0] for nodeid in ordered)
    numbers: Counter[str] = Counter()
    tests = []
    for nodeid in ordered:
        case = cases[nodeid]
        base, bracket, _ = nodeid.partition("[")
        path, _, method = base.partition("::")
        unit = "unit" in Path(path).parts
        suite, name = describe(base)
        if not unit:
            apps = apps_of_test(path, method.split("::")[-1])
            if len(apps) == 1:
                suite = next(iter(apps)).title()
        name = name or Path(path).stem
        if bracket and totals[base] > 1:
            numbers[base] += 1
            name += f" (case {numbers[base]})"
        messages = tuple(case.notes.values())
        if case.failures:
            messages = tuple(
                f"{case.notes.get(phase, 'Failure')} during {'test execution' if phase == 'call' else phase}."
                for phase in case.failures
            )
        image = _screenshot(root, case, image_budget) if case.failures else None
        if image:
            image_budget -= len(image)
        tests.append(
            Result(
                suite,
                name,
                case.outcome,
                case.total,
                messages,
                Path(path).name,
                screenshot=image,
                unit=unit,
            )
        )
    return tests


def python_report(
    suite: str,
    code: int,
    elapsed: float,
    manifest: dict[str, Any] | None,
    root: Path,
    image_budget: int,
) -> Report:
    """Describe this pytest invocation, including aborted runs without final counts."""
    notice = ""
    if not manifest:
        notice = f"Pytest exit status {code}. No run manifest available."
    elif manifest.get("infrastructure_error"):
        notice = f"Pytest exit status {code}. Check the local run artifacts."
    elif not manifest.get("summary"):
        notice = f"Pytest exit status {code}. No final test counts recorded."
    elif code not in (0, 1):
        notice = f"Pytest exit status {code}. Results may be incomplete."
    tests = _results(manifest, root, image_budget) if manifest else []
    return Report(
        f"Python · {suite.title()}",
        summary_status(code, manifest),
        manifest or {},
        tests,
        elapsed,
        notice,
    )
