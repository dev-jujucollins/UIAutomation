"""Local email reporting never changes pytest results or sends by default."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from uiautomation.cli import main
from uiautomation.utils import local_runner


@pytest.mark.parametrize(
    "suite, expected",
    [
        ("smoke", "(smoke) and (settings or maps)"),
        ("journey", "(journey and not lifecycle and not maps_navigation) and (settings or maps)"),
        ("locators", "(locators) and (settings or maps)"),
        ("integration", "settings or maps"),
    ],
)
def test_marker_narrows_preset_without_changing_later_runs(
    tmp_path, monkeypatch, suite, expected
) -> None:
    run = MagicMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    original = local_runner.SUITES[suite].copy()
    assert main([suite, "-m", "settings or maps", "--artifacts-dir", str(tmp_path)]) == 0
    args = run.call_args.args[0][3:]  # skip python -m pytest
    assert args.count("-m") == 1
    assert args[args.index("-m") + 1] == expected
    assert ("--run-diagnostics" in args) == ("--run-diagnostics" in original)
    assert local_runner.SUITES[suite] == original


def test_raw_markers_can_override_a_narrowed_preset(tmp_path, monkeypatch) -> None:
    run = MagicMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    args = ["smoke", "-m", "settings", "--artifacts-dir", str(tmp_path)]
    assert main([*args, "--", "-m", "maps"]) == 0
    command = run.call_args.args[0][3:]
    assert command[command.index("-m") :][:4] == ["-m", "(smoke) and (settings)", "-m", "maps"]


def test_explicit_test_replaces_preset_and_preserves_cli_marker(tmp_path, monkeypatch) -> None:
    run = MagicMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    target = "tests/integration/test_settings.py::TestSettingsNavigation::test_navigate_to_general"
    args = ["smoke", target, "-m", "settings", "--artifacts-dir", str(tmp_path)]
    assert main(args) == 0
    command = run.call_args.args[0][3:]
    assert target in command and "smoke" not in command
    assert command[command.index("-m") + 1] == "settings"


def fake_pytest(command, **kwargs):
    root = Path(command[command.index("--artifacts-dir") + 1])
    manifest = root / "current"
    manifest.mkdir()
    (manifest / "run.json").write_text(
        json.dumps(
            {
                "run_id": "current",
                "worker": None,
                "summary": {"failed": 1},
                "results": [
                    {
                        "nodeid": "tests/integration/test_maps.py::test_route_preview[secret]",
                        "phase": "call",
                        "outcome": "failed",
                        "duration_seconds": 2,
                        "note": "AssertionError",
                    }
                ],
            }
        )
    )
    for index, arg in enumerate(command):
        if arg == "--html" or arg.startswith("--html="):
            path = command[index + 1] if arg == "--html" else arg.split("=", 1)[1]
            Path(path).write_text("<html>Current report</html>")
    return SimpleNamespace(returncode=1)


def test_default_run_never_loads_credentials_or_sends(tmp_path: Path, monkeypatch) -> None:
    run = MagicMock(side_effect=fake_pytest)
    send = MagicMock()
    settings = MagicMock(side_effect=AssertionError("configuration must not be accessed"))
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    monkeypatch.setattr(local_runner, "send_summary", send)
    monkeypatch.setattr(local_runner.EmailSettings, "load", settings)
    assert (
        main(
            [
                "run",
                "--suite",
                "smoke",
                "--artifacts-dir",
                str(tmp_path),
                "--",
                "--device-name",
                "Test Phone",
            ]
        )
        == 1
    )
    command = run.call_args.args[0]
    assert "--run-integration" in command and "Test Phone" in command
    assert "--html" not in command
    send.assert_not_called()
    settings.assert_not_called()


@pytest.mark.parametrize("code", [0, 1, 4, 5])
def test_delivery_errors_preserve_exit_code_without_secret_output(
    tmp_path: Path, monkeypatch, capsys, code
) -> None:
    monkeypatch.setattr(
        local_runner.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code)
    )
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: object())
    monkeypatch.setattr(
        local_runner, "send_summary", MagicMock(side_effect=RuntimeError("secret-password"))
    )
    assert local_runner.run_suite("unit", [], tmp_path, email=True) == code
    status = json.loads(next(tmp_path.glob("*/email-status.json")).read_text())
    assert status == {"status": "failed", "error_type": "RuntimeError"}
    captured = capsys.readouterr()
    assert "secret-password" not in captured.err + captured.out


def test_preview_uses_current_report_and_never_sends(tmp_path: Path, monkeypatch) -> None:
    stale = tmp_path / "stale"
    stale.mkdir()
    (stale / "run.json").write_text('{"run_id":"stale"}')
    monkeypatch.setattr(local_runner.subprocess, "run", fake_pytest)
    send = MagicMock()
    monkeypatch.setattr(local_runner, "send_summary", send)
    assert local_runner.run_suite("unit", [], tmp_path, preview=True) == 1
    body = next(tmp_path.glob("*/email.txt")).read_text()
    assert "Run: current" in body and "stale" not in body
    assert "HTML report attached" in body
    assert next(tmp_path.glob("*/pytest.html")).read_text() == "<html>Current report</html>"
    report = next(tmp_path.glob("*/report.html")).read_text()
    assert "Failures (1)" in report and "secret" not in report
    html = next(tmp_path.glob("*/email.html")).read_text()
    assert "Python · Unit" in html and "AssertionError during test execution" in html
    assert "secret" not in html and "stale" not in html
    send.assert_not_called()


def test_keychain_hint_reaches_cli_without_changing_result(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(local_runner.subprocess, "run", fake_pytest)
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: object())
    monkeypatch.setattr(
        local_runner,
        "send_summary",
        MagicMock(side_effect=local_runner.KeychainCredentialError(missing=True)),
    )
    assert local_runner.run_suite("unit", [], tmp_path, email=True) == 1
    assert "Account exactly matching username" in capsys.readouterr().err


def test_successful_opt_in_sends_once(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(local_runner.subprocess, "run", fake_pytest)
    settings = object()
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: settings)
    send = MagicMock()
    monkeypatch.setattr(local_runner, "send_summary", send)
    assert local_runner.run_suite("smoke", [], tmp_path, email=True) == 1
    send.assert_called_once()
    assert send.call_args.args[0] is settings
    assert send.call_args.kwargs["html_report"] == next(tmp_path.glob("*/report.html")).read_bytes()
    assert send.call_args.kwargs["html_body"] == next(tmp_path.glob("*/email.html")).read_text()
    assert "Current report" not in send.call_args.kwargs["html_report"].decode()
    assert json.loads(next(tmp_path.glob("*/email-status.json")).read_text())["status"] == "sent"


@pytest.mark.parametrize("suite,path", [("integration", "tests/integration"), ("all", "tests")])
def test_full_suite_cli_emails_report_without_marker_filter(tmp_path, monkeypatch, suite, path):
    run = MagicMock(side_effect=fake_pytest)
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: object())
    send = MagicMock()
    monkeypatch.setattr(local_runner, "send_summary", send)
    assert (
        main(
            [
                "run",
                "--suite",
                suite,
                "--email",
                "--artifacts-dir",
                str(tmp_path),
                "--",
                "--run-lifecycle",
                "--run-maps-navigation",
                "--run-diagnostics",
                "--device-name",
                "Test Simulator",
                "--platform-version",
                "27.0",
            ]
        )
        == 1
    )
    command = run.call_args.args[0]
    assert command[3:5] == [path, "--run-integration"]
    assert "-m" not in command[3:]
    assert "--run-lifecycle" in command and "Test Simulator" in command
    assert "--run-maps-navigation" in command and "--run-diagnostics" in command
    send.assert_called_once()
    assert suite in send.call_args.args[1]
    html = send.call_args.kwargs["html_body"]
    assert f"Python · {suite.title()}" in html and "Maps › route preview" in html
    assert "secret" not in html and "<strong>1</strong> failed" in html
    assert b"Results by app" in send.call_args.kwargs["html_report"]


def test_custom_html_destination_preserves_raw_details_locally(tmp_path, monkeypatch):
    report_path = tmp_path / "custom.html"
    run = MagicMock(side_effect=fake_pytest)
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: object())
    send = MagicMock()
    monkeypatch.setattr(local_runner, "send_summary", send)
    assert local_runner.run_suite("unit", [f"--html={report_path}"], tmp_path, email=True) == 1
    assert "--self-contained-html" in run.call_args.args[0]
    assert report_path.read_text() == "<html>Current report</html>"
    assert b"Current report" not in send.call_args.kwargs["html_report"]
    assert b"Failures (1)" in send.call_args.kwargs["html_report"]


@pytest.mark.parametrize("report_kind", ["missing", "stale", "oversized"])
def test_unavailable_report_sends_summary_without_stale_attachment(
    tmp_path, monkeypatch, report_kind
):
    report_path = tmp_path / "custom.html"
    if report_kind == "stale":
        report_path.write_text("old report")

    def run(*args, **kwargs):
        if report_kind == "oversized":
            report_path.write_bytes(b"x" * (local_runner.MAX_HTML_BYTES + 1))
        return SimpleNamespace(returncode=4)

    monkeypatch.setattr(local_runner.subprocess, "run", run)
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: object())
    send = MagicMock()
    monkeypatch.setattr(local_runner, "send_summary", send)
    assert local_runner.run_suite("unit", ["--html", str(report_path)], tmp_path, email=True) == 4
    assert send.call_args.kwargs["html_report"] is None
    assert "HTML attachment unavailable" in send.call_args.args[2]
    assert "old report" not in send.call_args.args[2]
    html = send.call_args.kwargs["html_body"]
    assert "USAGE ERROR" in html and "Pytest exit status 4" in html
    assert "Final counts unavailable" in html and "passed" not in html
    assert "HTML attachment unavailable" in html and "attached report.html" not in html


def test_explicit_selection_replaces_suite_paths(tmp_path, monkeypatch) -> None:
    run = MagicMock(return_value=MagicMock(returncode=0))
    monkeypatch.setattr(local_runner.subprocess, "run", run)
    assert local_runner.run_suite("smoke", ["-q"], tmp_path, selection=["tests/a.py::t"]) == 0
    command = run.call_args.args[0]
    assert command[3:5] == ["tests/a.py::t", "-q"]
    assert "smoke" not in command and "tests/integration" not in command


def test_malformed_phase_still_emails_status_only(tmp_path, monkeypatch):
    def run(command, **kwargs):
        root = Path(command[command.index("--artifacts-dir") + 1])
        folder = root / "current"
        folder.mkdir()
        (folder / "run.json").write_text(
            '{"summary":{"passed":1},"results":[{"outcome":"passed"}]}'
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(local_runner.subprocess, "run", run)
    monkeypatch.setattr(local_runner.EmailSettings, "load", lambda _: object())
    send = MagicMock()
    monkeypatch.setattr(local_runner, "send_summary", send)
    assert local_runner.run_suite("all", [], tmp_path, email=True) == 0
    send.assert_called_once()
    assert "INCOMPLETE" in send.call_args.args[1]
    assert send.call_args.kwargs["html_report"] is None
    assert "Final counts unavailable" in send.call_args.kwargs["html_body"]
