"""Run local pytest suites and optionally deliver a post-run summary."""

import json
import subprocess
import sys
from dataclasses import replace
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
from uiautomation.utils.html_report import render_email_html, render_report
from uiautomation.utils.python_report import python_report

SUITES = {
    "unit": ["tests/unit"],
    "integration": ["tests/integration", "--run-integration"],
    "all": ["tests", "--run-integration"],
    "smoke": ["tests/integration", "--run-integration", "-m", "smoke"],
    "locators": [
        "tests/integration",
        "--run-integration",
        "--run-diagnostics",
        "-m",
        "locators",
    ],
    "accessibility": [
        "tests/integration",
        "--run-integration",
        "--run-diagnostics",
        "-m",
        "accessibility",
    ],
    "snapshots": [
        "tests/integration",
        "--run-integration",
        "--run-diagnostics",
        "-m",
        "snapshots",
    ],
    "journey": [
        "tests/integration",
        "--run-integration",
        "-m",
        "journey and not lifecycle and not maps_navigation",
    ],
}
MAX_HTML_BYTES = 10 * 1024 * 1024


def filtered_preset(suite: str, markexpr: str) -> list[str]:
    """Narrow a suite with the CLI marker while preserving pytest's raw overrides."""
    selection = SUITES[suite].copy()
    if "-m" not in selection:
        return [*selection, "-m", markexpr]
    # Pytest keeps only the last -m. Group both sides to preserve any "or" clauses.
    index = selection.index("-m") + 1
    if markexpr.strip():
        selection[index] = f"({selection[index]}) and ({markexpr})"
    return selection


def _email_report(
    root: Path, suite: str, code: int, elapsed: float, manifest: dict[str, Any] | None
) -> tuple[str, bytes | None]:
    """Save only current, structured results for email. Keep raw pytest output local."""
    report = python_report(suite, code, elapsed, manifest, root, MAX_HTML_BYTES)
    attachment = None
    if report.tests and report.manifest.get("summary"):
        content = render_report(report).encode()
        if len(content) > MAX_HTML_BYTES and any(test.screenshot for test in report.tests):
            report = replace(
                report, tests=[replace(test, screenshot=None) for test in report.tests]
            )
            content = render_report(report).encode()
        try:
            (root / "report.html").write_bytes(content)
        except OSError:
            print("Could not save report.html.", file=sys.stderr)
        else:
            if len(content) <= MAX_HTML_BYTES:
                attachment = content
    return render_email_html(report, attached=attachment is not None), attachment


def run_suite(
    suite: str,
    pytest_args: list[str],
    artifacts: Path,
    email: bool = False,
    preview: bool = False,
    email_config: Path = Path("email.local"),
    selection: list[str] | None = None,
) -> int:
    """Keep pytest's exit status even if configuration or email delivery fails.

    ``selection`` can specify explicit test IDs or a narrowed preset. In either case
    ``suite`` only labels the run.
    """
    root = artifacts.resolve() / f"local-{uuid4().hex}"
    root.mkdir(parents=True)
    report_options: list[str] = []
    if email or preview:
        # Leave any explicit pytest-html destination to pytest. It stays local.
        if not any(arg == "--html" or arg.startswith("--html=") for arg in pytest_args):
            report_options = ["--html", str(root / "pytest.html")]
        report_options.append("--self-contained-html")
    command = [
        sys.executable,
        "-m",
        "pytest",
        *(SUITES[suite] if selection is None else selection),
        *pytest_args,
        *report_options,
        "--artifacts-dir",
        str(root),
    ]
    started = monotonic()
    try:
        code = subprocess.run(command, check=False).returncode
        if code < 0:
            code = 128 - code
    except KeyboardInterrupt:
        code = 130
    except OSError:
        print("Unable to start pytest.", file=sys.stderr)
        code = 127
    elapsed = monotonic() - started
    print(f"Run artifacts: {root}")
    if not email and not preview:
        return code
    delivery = {"status": "preview" if preview else "failed"}
    try:
        manifest = None
        for path in root.glob("*/run.json"):
            try:
                candidate = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(candidate, dict) and candidate.get("worker") is None:
                    manifest = candidate
                    break
            except (OSError, ValueError, RecursionError):
                continue
        try:
            subject, body = render_summary(suite, code, elapsed, manifest)
            html_body, html_report = _email_report(root, suite, code, elapsed, manifest)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            # A damaged phase record must not suppress the exit-status email.
            print("Invalid pytest manifest. Reporting exit status only.", file=sys.stderr)
            subject, body = render_summary(suite, code, elapsed, None)
            html_body, html_report = _email_report(root, suite, code, elapsed, None)
        body += f"Local run artifacts: {root}\n"
        if html_report is not None:
            body += f"HTML report attached as report.html. Local report: {root / 'report.html'}\n"
        else:
            body += (
                "HTML attachment unavailable (no final results, write failure, or over 10 MB).\n"
            )
            print(
                "HTML report unavailable; email summary will have no attachment.", file=sys.stderr
            )
        (root / "email.html").write_text(html_body, encoding="utf-8")
        (root / "email.txt").write_text(body, encoding="utf-8")
        if email:
            send_summary(
                EmailSettings.load(email_config),
                subject,
                body,
                html_report=html_report,
                html_body=html_body,
            )
            delivery["status"] = "sent"
            print("Email summary sent.")
        else:
            print(f"Email preview: {root / 'email.html'}")
    except Exception as error:
        # Exception messages can contain provider credentials or account data.
        delivery = {"status": "failed", "error_type": type(error).__name__}
        hint = (
            str(error)
            if isinstance(error, KeychainCredentialError)
            else "Check email settings, Keychain, and SMTP access."
        )
        print(
            f"Email reporting failed ({type(error).__name__}); pytest exit status preserved. {hint}",
            file=sys.stderr,
        )
    try:
        (root / "email-status.json").write_text(json.dumps(delivery, indent=2), encoding="utf-8")
    except OSError:
        print(
            "Unable to save email delivery status; pytest exit status preserved.", file=sys.stderr
        )
    return code
