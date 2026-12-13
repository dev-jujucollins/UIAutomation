"""Generate a local, offline report from finished iOS test runs."""

from __future__ import annotations

import json
import os
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from uiautomation.utils.records import MAX_MANIFEST_BYTES, RecordedRun, read_runs
from uiautomation.utils.selection import app_name, apps_of_test
from uiautomation.utils.xcresult import NODE_PREFIX, RUNNER, screenshots_from_manifest


def _app(nodeid: str) -> str:
    if nodeid.startswith(NODE_PREFIX):
        suite = nodeid.removeprefix(NODE_PREFIX).partition("/")[0]
        return (app_name(suite.removesuffix("Tests")) or "other").title()
    names = apps_of_test(nodeid.partition("::")[0], nodeid.split("::")[-1])
    return min(names, default="other").title()


def _swift_screenshots(folder: Path) -> dict[str, Path]:
    directory = folder / "screenshots"
    manifest = directory / "manifest.json"
    try:
        if (
            directory.is_symlink()
            or manifest.is_symlink()
            or manifest.stat().st_size > MAX_MANIFEST_BYTES
        ):
            return {}
        return screenshots_from_manifest(json.loads(manifest.read_text()), directory)
    except (OSError, ValueError, RecursionError):
        return {}


def _links(paths: dict[str, Path], root: Path, output: Path) -> dict[str, str]:
    """Link existing local files inside the artifact tree, without copying their contents."""
    links = {}
    for label, path in paths.items():
        try:
            resolved = path.resolve()
            if resolved.is_relative_to(root) and resolved.is_file():
                relative = os.path.relpath(resolved, output.parent)
                links[label] = quote(Path(relative).as_posix())
        except (OSError, RuntimeError, ValueError):
            continue
    return links


def _run_data(run: RecordedRun, root: Path, output: Path) -> dict[str, Any]:
    folder = run.folder
    swift = run.runner == RUNNER
    screenshots = _swift_screenshots(folder) if swift else {}
    cases = []
    for nodeid, case in run.tests.items():
        links: dict[str, Path] = {}
        for phase, directories in case.failures.items():
            for raw in directories:
                directory = Path(raw)
                if not directory.is_absolute():
                    directory = folder / directory
                # CI downloads have a different root from the machine that ran pytest.
                if not directory.is_relative_to(root) or not directory.is_dir():
                    directory = folder / directory.name
                for file in ("screen.png", "failure.json", "page.xml", "appium.log"):
                    links[f"{phase} · {file}"] = directory / file
        if swift and case.failures:
            identifier = nodeid.removeprefix(NODE_PREFIX) + "()"
            if identifier in screenshots:
                links["Screenshot"] = screenshots[identifier]
            links["Xcode output"] = folder / "xcodebuild.log"
        cases.append(
            {
                "app": _app(nodeid),
                "test": nodeid,
                "outcome": case.outcome,
                "seconds": round(case.total, 4),
                "setup": case.seconds.get("setup"),
                "operations": case.operations,
                "phases": list(case.failures),
                "links": _links(links, root, output),
            }
        )
    paths = {"Run details": folder / "run.json"}
    if folder.parent.name.startswith("local-"):
        paths["HTML report"] = folder.parent / "report.html"
    if run.issue:
        paths["Log"] = folder / ("xcodebuild.log" if swift else "appium.log")
    return {
        "when": run.finished,
        "runner": "Swift" if swift else "Python",
        "runtime": run.runtime,
        "target": " · ".join(filter(None, (run.device, run.kind, run.display))),
        "issue": run.issue,
        "links": _links(paths, root, output),
        "cases": cases,
    }


def write_dashboard(root: Path, output: Path, last_runs: int | None = None) -> int:
    """Write a self-contained HTML dashboard and return the number of included runs."""
    if output.suffix.lower() != ".html" or output.is_symlink():
        raise ValueError("Choose an .html file for --output, without a symbolic link")
    root = root.resolve()
    output = output.resolve()
    runs, _ = read_runs(root, integration_only=True)
    if last_runs is not None:
        if last_runs <= 0:
            raise ValueError("--runs must be positive")
        runs = runs[-last_runs:]
    values = [_run_data(run, root, output) for run in runs]
    # The data element must never contain a literal closing script tag.
    payload = json.dumps(values, separators=(",", ":")).replace("<", r"\u003c")
    resources = files(__package__)
    page = resources.joinpath("index.html").read_text(encoding="utf-8")
    for name in ("dashboard.css", "dashboard.js"):
        page = page.replace(
            "{{" + name + "}}", resources.joinpath(name).read_text(encoding="utf-8")
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".dashboard-{uuid4().hex}.tmp")
    try:
        temporary.write_text(page.replace("{{data}}", payload), encoding="utf-8")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return len(values)
