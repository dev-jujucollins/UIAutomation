"""Compare two iOS runtimes: which tests changed outcome and which screens changed UI.

Each side uses the newest result of every test, and the newest snapshot of every
screen, from finished runs on that runtime, so partial runs combine.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from uiautomation.utils.ui_snapshots import diff_elements, load_snapshots

MAX_MANIFEST_BYTES = 20_000_000


@dataclass
class RuntimeResults:
    """The newest outcome of each test and snapshot of each screen on one runtime."""

    runs: int = 0
    tests: dict[str, tuple[str, str]] = field(default_factory=dict)  # nodeid -> (when, outcome)
    screens: dict[str, tuple[str, Counter[str]]] = field(default_factory=dict)

    def outcome(self, nodeid: str) -> str:
        return self.tests[nodeid][1]


def combined_outcomes(results: list[dict[str, Any]]) -> dict[str, str]:
    """One outcome per test from its phase records, by the rule ``RunReport`` uses.

    A failure in any phase fails the test; otherwise the call phase decides, and a test
    skipped during setup is skipped.
    """
    outcomes: dict[str, str] = {}
    for result in results:
        nodeid, phase, outcome = result["nodeid"], result["phase"], result["outcome"]
        previous = outcomes.get(nodeid)
        if previous == "failed":
            continue
        if outcome == "failed" or phase == "call":
            outcomes[nodeid] = outcome
        elif outcome == "skipped" and previous is None:
            outcomes[nodeid] = "skipped"
    return outcomes


def load_runtime(root: Path, runtime: str, device: str | None = None) -> RuntimeResults:
    """Gather the newest test outcomes and screen snapshots for one runtime.

    Args:
        root: Directory searched recursively for ``run.json`` manifests.
        runtime: iOS version as recorded in the manifests, e.g. ``27.2``.
        device: Only runs on this simulator or device name; None takes any.
    """
    side = RuntimeResults()
    for path in sorted(root.rglob("run.json")):
        try:
            if path.stat().st_size > MAX_MANIFEST_BYTES:
                continue
            run = json.loads(path.read_text(encoding="utf-8"))
            target = run.get("target") or {}
            if str(target.get("platform_version")) != runtime:
                continue
            if device is not None and target.get("device_name") != device:
                continue
            when = str(run.get("finished_at") or run.get("started_at") or "")
            # Snapshots are saved by workers too, so take them from every manifest.
            for screen, elements in load_snapshots(path.parent).items():
                if screen not in side.screens or when >= side.screens[screen][0]:
                    side.screens[screen] = (when, elements)
            # Test results come from finished controller manifests, as in `history`.
            if not run.get("finished_at") or run.get("worker") is not None:
                continue
            side.runs += 1
            for nodeid, outcome in combined_outcomes(run["results"]).items():
                if nodeid not in side.tests or when >= side.tests[nodeid][0]:
                    side.tests[nodeid] = (when, outcome)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return side


def compare_runtimes(
    root: Path, before: str, after: str, device: str | None = None
) -> dict[str, Any]:
    """Describe what changed from runtime ``before`` to runtime ``after``."""
    old, new = load_runtime(root, before, device), load_runtime(root, after, device)
    tests: dict[str, list[str]] = {
        "regressed": [],
        "fixed": [],
        "still_failing": [],
        "newly_skipped": [],
        "only_before": sorted(set(old.tests) - set(new.tests)),
        "only_after": sorted(set(new.tests) - set(old.tests)),
    }
    unchanged = 0
    for nodeid in sorted(set(old.tests) & set(new.tests)):
        was, now = old.outcome(nodeid), new.outcome(nodeid)
        if was == "passed" and now == "failed":
            tests["regressed"].append(nodeid)
        elif was == "failed" and now == "passed":
            tests["fixed"].append(nodeid)
        elif was == "failed" and now == "failed":
            tests["still_failing"].append(nodeid)
        elif was != "skipped" and now == "skipped":
            tests["newly_skipped"].append(nodeid)
        else:
            unchanged += 1
    screens: dict[str, dict[str, dict[str, int]]] = {}
    for screen in sorted(set(old.screens) & set(new.screens)):
        added, removed = diff_elements(old.screens[screen][1], new.screens[screen][1])
        screens[screen] = {
            "added": dict(sorted(added.items())),
            "removed": dict(sorted(removed.items())),
        }
    return {
        "before": {
            "runtime": before,
            "runs": old.runs,
            "tests": len(old.tests),
            "screens": len(old.screens),
        },
        "after": {
            "runtime": after,
            "runs": new.runs,
            "tests": len(new.tests),
            "screens": len(new.screens),
        },
        "device": device,
        "tests": tests,
        "unchanged_tests": unchanged,
        "screens": screens,
        "screens_only_before": sorted(set(old.screens) - set(new.screens)),
        "screens_only_after": sorted(set(new.screens) - set(old.screens)),
    }


def has_regressions(report: dict[str, Any]) -> bool:
    """Whether any test that passed before fails now."""
    return bool(report["tests"]["regressed"])


def format_comparison(report: dict[str, Any], limit: int = 25) -> str:
    """Render a comparison for the terminal, most important changes first."""
    before, after = report["before"], report["after"]
    lines = [
        f"iOS {before['runtime']} → iOS {after['runtime']}"
        + (f" on {report['device']}" if report["device"] else ""),
        f"  {before['runtime']}: {before['runs']} runs, {before['tests']} tests, "
        f"{before['screens']} screens",
        f"  {after['runtime']}: {after['runs']} runs, {after['tests']} tests, "
        f"{after['screens']} screens",
    ]
    if not before["tests"] and not before["screens"]:
        lines.append(f"\nNo runs found for iOS {before['runtime']}.")
    if not after["tests"] and not after["screens"]:
        lines.append(f"\nNo runs found for iOS {after['runtime']}.")

    titles = {
        "regressed": "Regressed (passed before, fails now)",
        "fixed": "Fixed (failed before, passes now)",
        "still_failing": "Still failing",
        "newly_skipped": "Newly skipped",
        "only_before": f"Only run on {before['runtime']}",
        "only_after": f"Only run on {after['runtime']}",
    }
    for key, title in titles.items():
        nodeids = report["tests"][key]
        if not nodeids:
            continue
        lines += ["", f"{title}: {len(nodeids)}"]
        lines += [f"  {nodeid}" for nodeid in nodeids[:limit]]
        if len(nodeids) > limit:
            lines.append(f"  ... {len(nodeids) - limit} more")
    lines += ["", f"Unchanged tests: {report['unchanged_tests']}"]

    changed = {
        name: diff for name, diff in report["screens"].items() if diff["added"] or diff["removed"]
    }
    same = len(report["screens"]) - len(changed)
    lines += ["", f"Screens with UI changes: {len(changed)} (unchanged: {same})"]
    if changed:
        lines.append("  + newly visible, - no longer visible (gone, hidden, or renamed)")
    for name, diff in changed.items():
        lines.append(f"  {name}")
        for sign, key in (("+", "added"), ("-", "removed")):
            items = list(diff[key].items())
            for element, count in items[:limit]:
                lines.append(f"    {sign} {element}" + (f"  (×{count})" if count > 1 else ""))
            if len(items) > limit:
                lines.append(f"    {sign} ... {len(items) - limit} more")
    for key, side in (("screens_only_before", before), ("screens_only_after", after)):
        if report[key]:
            lines.append(f"  Only captured on {side['runtime']}: {', '.join(report[key])}")
    return "\n".join(lines)
