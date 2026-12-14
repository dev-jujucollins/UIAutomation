"""Adapt Swift (XCUITest) results to the shared HTML report and email."""

from __future__ import annotations

from typing import Any

from uiautomation.utils import html_report
from uiautomation.utils.html_report import Report, Result
from uiautomation.utils.xcresult import SwiftTest

MAX_EMBEDDED_SCREENSHOT_BYTES = html_report.MAX_EMBEDDED_SCREENSHOT_BYTES
format_duration = html_report.format_duration
_SKIP_PREFIX = "Test skipped - "
_INFRASTRUCTURE_ERRORS = {
    "missing_script": "The Swift run script is missing. Start from the repository root.",
    "simulator_reservation": "Unable to reserve the local simulators for this run.",
    "simulator_setup": "The simulator runtime was unavailable or still starting.",
    "launch": "The Swift test process could not start.",
    "interrupted": "The Swift test run was interrupted.",
    "result_bundle": "Xcode's result bundle could not be read. Test outcomes are unknown.",
    "no_tests": "Xcode returned no tests. Check the build log and selected test plan.",
}


def verdict(manifest: dict[str, Any]) -> str:
    """One word for the run: failed, passed, or (nothing ran) error."""
    if manifest.get("infrastructure_error"):
        return "error"
    summary = manifest.get("summary") or {}
    if summary.get("failed"):
        return "failed"
    if summary.get("passed") or summary.get("skipped"):
        return "passed" if manifest.get("exit_status") in (0, None) else "failed"
    return "failed"


def _infrastructure_message(manifest: dict[str, Any]) -> str:
    return _INFRASTRUCTURE_ERRORS.get(str(manifest.get("infrastructure_error")), "Run incomplete.")


def _report(
    manifest: dict[str, Any],
    tests: list[SwiftTest],
    label: str,
    screenshots: dict[str, bytes] | None = None,
    result_bundle: str | None = None,
) -> Report:
    screenshots = screenshots or {}
    results = [
        Result(
            test.suite.removesuffix("Tests") or test.suite,
            test.name,
            test.outcome,
            test.duration_seconds,
            tuple(m.removeprefix(_SKIP_PREFIX) for m in test.messages),
            test.location,
            screenshots.get(test.identifier),
        )
        for test in tests
    ]
    return Report(
        label,
        verdict(manifest).upper(),
        manifest,
        results,
        float(manifest.get("duration_seconds") or 0),
        _infrastructure_message(manifest) if manifest.get("infrastructure_error") else "",
        result_bundle,
    )


def render_report(
    manifest: dict[str, Any],
    tests: list[SwiftTest],
    label: str,
    screenshots: dict[str, bytes] | None = None,
    result_bundle: str | None = None,
) -> str:
    """Build the full report as one HTML file with no external resources.

    Args:
        manifest: The run manifest from ``xcresult.build_manifest``.
        tests: The run's tests, in the order to show them.
        label: What was run, e.g. ``Swift · Smoke``.
        screenshots: Failure screenshots (JPEG or PNG bytes) keyed by Xcode test identifier.
        result_bundle: Local path of the ``.xcresult`` bundle, shown for deeper debugging.
    """
    return html_report.render_report(_report(manifest, tests, label, screenshots, result_bundle))


def render_email_html(
    manifest: dict[str, Any], tests: list[SwiftTest], label: str, *, attached: bool = True
) -> str:
    """Build the Swift email with the same layout as Python runs."""
    return html_report.render_email_html(_report(manifest, tests, label), attached=attached)
