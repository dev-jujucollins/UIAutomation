"""Run the Swift (XCUITest) suite, record it like a pytest run, and optionally email it."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from uiautomation.utils.email_reporting import (
    EmailSettings,
    KeychainCredentialError,
    render_summary,
    send_summary,
)
from uiautomation.utils.run_reporting import working_tree_dirty
from uiautomation.utils.simulator_control import reserve_simulator_pool
from uiautomation.utils.simulator_health import (
    TIMEOUT_VARIABLE,
    simulator_problem,
    simulator_version,
    wait_for_simulators,
)
from uiautomation.utils.swift_report import render_email_html, render_report
from uiautomation.utils.xcodebuild_output import XcodebuildProgress
from uiautomation.utils.xcresult import (
    SwiftTest,
    build_manifest,
    export_failure_screenshots,
    flatten_tests,
    read_test_results,
)

RUN_SCRIPT = Path("swift") / "run-tests.sh"
MAX_HTML_BYTES = 10 * 1024 * 1024
SWIFT_EVIDENCE = (
    "Screen recordings, step logs, and accessibility hierarchies remain in the result "
    "bundle on the Mac."
)


def _probe(command: list[str], cwd: Path) -> str | None:
    """Read a bounded version probe; a missing tool is reported as unavailable."""
    try:
        result = subprocess.run(  # noqa: S603
            command, cwd=cwd, capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def collect_environment(repository: Path) -> dict[str, Any]:
    """Capture the commit and tool versions behind a Swift run."""
    return {
        "commit": _probe(["git", "rev-parse", "HEAD"], repository),
        "working_tree_dirty": working_tree_dirty(repository),
        "python": platform.python_version(),
        "host_platform": platform.system(),
        "tools": {"xcode": _probe(["xcodebuild", "-version"], repository)},
    }


def run_label(plan: str | None, tests: list[str]) -> str:
    """Name a run for subjects and report headers, e.g. ``Swift · Smoke``."""
    if tests:
        shown = ", ".join(tests[:3]) + (f" +{len(tests) - 3} more" if len(tests) > 3 else "")
        return f"Swift · {shown}"
    return f"Swift · {plan or 'All'}"


def _command(
    script: Path,
    bundle: Path,
    tests: list[str],
    *,
    plan: str | None,
    device: str | None,
    os_version: str | None,
    udid: str | None,
    lifecycle: bool,
    maps_navigation: bool,
    diagnostics: bool,
    extra: list[str],
) -> list[str]:
    """Translate the run's options into ``run-tests.sh`` arguments."""
    command = [str(script), "--result-bundle", str(bundle)]
    for option, value in (
        ("--plan", plan),
        ("--device", device),
        ("--os", os_version),
        ("--udid", udid),
    ):
        if value is not None:
            command += [option, value]
    for option, enabled in (
        ("--lifecycle", lifecycle),
        ("--maps-navigation", maps_navigation),
        ("--diagnostics", diagnostics),
    ):
        if enabled:
            command.append(option)
    command += tests
    if extra:
        command += ["--", *extra]
    return command


def _load_screenshots(bundle: Path, folder: Path, tests: list[SwiftTest]) -> dict[str, bytes]:
    """Read failure screenshots; a report without pictures beats no report."""
    if not any(test.outcome == "failed" for test in tests):
        return {}
    try:
        return {
            identifier: path.read_bytes()
            for identifier, path in export_failure_screenshots(bundle, folder).items()
        }
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Failure screenshots could not be exported; report has none.", file=sys.stderr)
        return {}


def _wait_for_simulators(os_version: str | None, udid: str | None) -> str | None:
    """Wait out runtime re-mounts before xcodebuild starts; returns an error, if any."""
    try:
        version = simulator_version(udid) if udid else os_version
        wait_for_simulators(version)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None  # simctl itself failed; xcodebuild reports the real problem
    except RuntimeError as error:
        return str(error)
    return None


def _execute(command: list[str], log: Path, *, verbose: bool = False) -> int:
    """Run the script, keeping xcodebuild's full output in ``log``.

    The terminal gets one line per test (or the raw output with ``verbose``); compiler
    errors are repeated in full if the build fails before any test runs.
    """
    progress = XcodebuildProgress(
        lambda line: print(line, flush=True), color=sys.stdout.isatty() and not verbose
    )
    if not verbose:
        print("Building… (--verbose shows xcodebuild's own output)", flush=True)
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(  # noqa: S603
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
            # This runner already waited for simulators; the script needn't again.
            env={**os.environ, TIMEOUT_VARIABLE: "0"},
        )
        try:
            for line in process.stdout or ():
                output.write(line)
                if verbose:
                    sys.stdout.write(line)
                else:
                    progress.feed(line)
            code = process.wait()
        except KeyboardInterrupt:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
            raise
    if verbose:
        return code
    tests_ran = any(progress.counts.values())
    if tests_ran:
        print(f"\n{progress.summary()}")
    if code != 0 and not tests_ran:
        if progress.build_errors:
            print("\nBuild failed:", file=sys.stderr)
            for error in dict.fromkeys(progress.build_errors):
                print(f"  {error}", file=sys.stderr)
        else:
            print("\nxcodebuild stopped before any test ran.", file=sys.stderr)
    if code != 0:
        print(f"Full xcodebuild output: {log}", file=sys.stderr)
    return code


def _start_run(
    command: list[str], log: Path, os_version: str | None, udid: str | None, verbose: bool
) -> tuple[int, str | None]:
    """Separate failures before XCTest starts from failures in the tests."""
    if not Path(command[0]).is_file():
        print(f"{RUN_SCRIPT} not found; run this from the repository root.", file=sys.stderr)
        return 127, "missing_script"
    try:
        reservation = reserve_simulator_pool()
    except OSError as error:
        print(error, file=sys.stderr)
        return 1, "simulator_reservation"
    try:
        with reservation:
            if (problem := _wait_for_simulators(os_version, udid)) is not None:
                print(problem, file=sys.stderr)
                return 1, "simulator_setup"
            code = _execute(command, log, verbose=verbose)
    except KeyboardInterrupt:
        return 130, "interrupted"
    except OSError:
        print("Unable to start the Swift test run.", file=sys.stderr)
        return 127, "launch"
    if code < 0 or code == 130:
        return (128 - code if code < 0 else code), "interrupted"
    return code, None


def run_swift(
    tests: list[str],
    artifacts: Path,
    *,
    plan: str | None = None,
    device: str | None = None,
    os_version: str | None = None,
    udid: str | None = None,
    lifecycle: bool = False,
    maps_navigation: bool = False,
    diagnostics: bool = False,
    email: bool = False,
    preview: bool = False,
    email_config: Path = Path("email.local"),
    extra: list[str] | None = None,
    verbose: bool = False,
) -> int:
    """Run Swift tests and keep xcodebuild's exit status whatever reporting does.

    Every run leaves ``run.json`` and ``report.html`` beside its result bundle, so
    ``uiautomation history`` covers Swift runs. Email is opt-in, as for pytest runs.

    Args:
        tests: Test classes or ``Class/testMethod`` names; empty runs the plan.
        artifacts: Root directory for run artifacts.
        plan: Test plan name (``All``, ``Smoke``, ``Journey``).
        device: Simulator name.
        os_version: iOS version of the simulator.
        udid: Exact simulator, instead of ``device`` and ``os_version``.
        lifecycle: Enable tests that save and delete their own data.
        maps_navigation: Enable the Maps guidance test.
        diagnostics: Enable locator-health and accessibility diagnostics.
        email: Send the summary and report.
        preview: Write the summary and report without sending.
        email_config: Nonsecret SMTP settings file.
        extra: Arguments passed to xcodebuild unchanged.
        verbose: Print xcodebuild's raw output instead of one line per test.
    """
    repository = Path.cwd()
    script = repository / RUN_SCRIPT
    run_id = uuid4().hex
    root = artifacts.resolve() / f"local-{uuid4().hex}"
    run_dir = root / run_id
    run_dir.mkdir(parents=True)
    bundle = run_dir / "results.xcresult"
    command = _command(
        script,
        bundle,
        tests,
        plan=plan,
        device=device,
        os_version=os_version,
        udid=udid,
        lifecycle=lifecycle,
        maps_navigation=maps_navigation,
        diagnostics=diagnostics,
        extra=extra or [],
    )
    log = run_dir / "xcodebuild.log"
    started_at = datetime.now(UTC)
    started = monotonic()
    code, infrastructure_error = _start_run(command, log, os_version, udid, verbose)
    elapsed = monotonic() - started
    print(f"Run artifacts: {root}")

    label = run_label(plan, tests)
    options = {
        "run_lifecycle": lifecycle,
        "run_maps_navigation": maps_navigation,
        "run_diagnostics": diagnostics,
        "plan": plan,
    }
    environment = (
        {} if infrastructure_error == "missing_script" else collect_environment(repository)
    )
    results: list[SwiftTest] = []
    manifest: dict[str, Any] | None = None
    if not infrastructure_error:
        try:
            results = flatten_tests(read_test_results(bundle, "tests"))
            if results:
                failed = any(test.outcome == "failed" for test in results)
                manifest = build_manifest(
                    read_test_results(bundle, "summary"),
                    results,
                    run_id=run_id,
                    # Use pytest's 1 for assertion failures, preserving the process exit code.
                    exit_status=1 if failed else code,
                    options=options,
                    environment=environment,
                )
            else:
                infrastructure_error = "no_tests"
        except (OSError, ValueError, TypeError, OverflowError, subprocess.SubprocessError) as error:
            infrastructure_error = "result_bundle"
            print(f"Unable to read Swift results ({type(error).__name__}).", file=sys.stderr)
    if manifest is None:
        # No invented test outcomes. A missing bundle cannot establish which tests ran.
        results = []
        manifest = build_manifest(
            {}, [], run_id=run_id, exit_status=code, options=options, environment=environment
        )
        manifest.update(
            infrastructure_error=infrastructure_error,
            started_at=started_at.isoformat(),
            duration_seconds=round(elapsed, 6),
            target={
                "kind": "simulator",
                "device_name": None if udid else device,
                "platform_version": None if udid else os_version,
                "model": None,
            },
            selection={"tests": tests},
        )
    if log.is_file():
        manifest["xcodebuild_log"] = log.name
    report: bytes | None = None
    try:
        problem = simulator_problem(
            message for test in results if test.outcome == "failed" for message in test.messages
        )
        if problem:
            manifest["simulator_problem"] = problem
        (run_dir / "run.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        screenshots = _load_screenshots(bundle, run_dir / "screenshots", results)
        evidence = str(bundle) if bundle.exists() else None
        report = render_report(manifest, results, label, screenshots, evidence).encode()
        if len(report) > MAX_HTML_BYTES:
            # Still too big for email with every screenshot at its cap: drop the pictures.
            report = render_report(manifest, results, label, None, evidence).encode()
        (root / "report.html").write_bytes(report)
        print(f"HTML report: {root / 'report.html'}")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(
            f"Swift run could not be recorded ({type(error).__name__}); "
            "xcodebuild exit status preserved.",
            file=sys.stderr,
        )
    if not email and not preview:
        return code

    delivery = {"status": "preview" if preview else "failed"}
    try:
        status = manifest["exit_status"]
        subject, body = render_summary(
            label,
            status,
            elapsed,
            manifest,
            exit_label="Exit status",
            evidence="See local run artifacts for details."
            if infrastructure_error
            else SWIFT_EVIDENCE,
        )
        body += f"Local run artifacts: {root}\n"
        if report is not None:
            body += f"HTML report attached as report.html. Local report: {root / 'report.html'}\n"
        else:
            body += "HTML attachment unavailable (the run could not be read).\n"
        html_body = render_email_html(manifest, results, label, attached=report is not None)
        (root / "email.txt").write_text(body, encoding="utf-8")
        (root / "email.html").write_text(html_body, encoding="utf-8")
        if email:
            send_summary(
                EmailSettings.load(email_config),
                subject,
                body,
                html_report=report,
                html_body=html_body,
            )
            delivery["status"] = "sent"
            print("Email summary sent.")
        else:
            print(f"Email preview: {root / 'email.txt'}")
    except Exception as error:
        # Exception messages can contain provider credentials or account data.
        delivery = {"status": "failed", "error_type": type(error).__name__}
        hint = (
            str(error)
            if isinstance(error, KeychainCredentialError)
            else "Check email settings, Keychain, and SMTP access."
        )
        print(
            f"Email reporting failed ({type(error).__name__}); "
            f"xcodebuild exit status preserved. {hint}",
            file=sys.stderr,
        )
    try:
        (root / "email-status.json").write_text(json.dumps(delivery, indent=2), encoding="utf-8")
    except OSError:
        print("Unable to save email delivery status.", file=sys.stderr)
    return code
