"""Swift runs keep xcodebuild's exit status and report like pytest runs."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from swift_samples import SUMMARY, TESTS

from uiautomation import cli
from uiautomation.utils import swift_runner


@pytest.fixture
def swift_run(tmp_path: Path, monkeypatch):
    """A repository with a run script, a fake xcodebuild result, and no real tools."""
    (tmp_path / "swift").mkdir()
    (tmp_path / "swift" / "run-tests.sh").write_text("#!/bin/bash\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    run = MagicMock(return_value=65)
    monkeypatch.setattr(swift_runner, "_execute", run)
    monkeypatch.setattr(swift_runner, "collect_environment", lambda _: {"commit": "abc"})
    monkeypatch.setattr(
        swift_runner, "read_test_results", lambda _, kind: SUMMARY if kind == "summary" else TESTS
    )
    monkeypatch.setattr(swift_runner, "export_failure_screenshots", lambda *_: {})
    send = MagicMock()
    monkeypatch.setattr(swift_runner, "send_summary", send)
    monkeypatch.setattr(swift_runner.EmailSettings, "load", MagicMock(return_value="settings"))
    return SimpleNamespace(root=tmp_path, run=run, send=send)


def _artifacts(root: Path) -> Path:
    (folder,) = (root / "artifacts").glob("local-*")
    return folder


def _failure_manifest(root: Path, reason: str, status: int) -> dict:
    (path,) = _artifacts(root).glob("*/run.json")
    manifest = json.loads(path.read_text())
    assert manifest["runner"] == "xcuitest"
    assert manifest["infrastructure_error"] == reason
    assert manifest["exit_status"] == status
    assert manifest["summary"] == {} and manifest["results"] == []
    assert manifest["started_at"] <= manifest["finished_at"]
    assert manifest["duration_seconds"] >= 0
    return manifest


def test_every_run_is_recorded_and_never_emails_by_default(swift_run) -> None:
    code = swift_runner.run_swift(
        ["SettingsTests"], Path("artifacts"), lifecycle=True, device="Disposable"
    )
    # xcodebuild's own status is returned; the manifest uses pytest's "1: tests failed".
    assert code == 65
    folder = _artifacts(swift_run.root)
    (manifest_path,) = folder.glob("*/run.json")
    manifest = json.loads(manifest_path.read_text())
    assert manifest["exit_status"] == 1 and manifest["runner"] == "xcuitest"
    assert manifest["options"]["run_lifecycle"] is True
    assert "infrastructure_error" not in manifest
    assert "Failures (1)" in (folder / "report.html").read_text()
    assert not (folder / "email.txt").exists()
    swift_run.send.assert_not_called()
    command = swift_run.run.call_args.args[0]
    assert command[0].endswith("swift/run-tests.sh")
    assert command[1] == "--result-bundle" and command[2].endswith("results.xcresult")
    assert command[3:] == ["--device", "Disposable", "--lifecycle", "SettingsTests"]


def test_options_translate_to_the_run_script(swift_run) -> None:
    swift_runner.run_swift(
        [],
        Path("artifacts"),
        verbose=True,
        plan="Smoke",
        device="iPhone 18 Pro",
        os_version="27.2",
        maps_navigation=True,
        diagnostics=True,
        extra=["-test-iterations", "3"],
    )
    assert swift_run.run.call_args.kwargs["verbose"] is True
    assert swift_run.run.call_args.args[0][3:] == [
        "--plan",
        "Smoke",
        "--device",
        "iPhone 18 Pro",
        "--os",
        "27.2",
        "--maps-navigation",
        "--diagnostics",
        "--",
        "-test-iterations",
        "3",
    ]


def test_preview_writes_the_email_without_sending(swift_run, capsys) -> None:
    assert swift_runner.run_swift([], Path("artifacts"), plan="Smoke", preview=True) == 65
    folder = _artifacts(swift_run.root)
    body = (folder / "email.txt").read_text()
    assert body.startswith("[UIAutomation] FAILED — Swift · Smoke\nExit status: 1\n")
    assert "Results: 1 passed, 1 failed, 1 skipped" in body
    assert "swift::SettingsTests/testNavigateToGeneral (call)" in body
    assert "Appium" not in body and "result bundle" in body
    assert "FAILED" in (folder / "email.html").read_text()
    assert json.loads((folder / "email-status.json").read_text()) == {"status": "preview"}
    swift_run.send.assert_not_called()
    assert "Email preview:" in capsys.readouterr().out


def test_email_sends_once_with_html_body_and_report(swift_run) -> None:
    swift_runner.run_swift([], Path("artifacts"), email=True, email_config=Path("mail.json"))
    swift_run.send.assert_called_once()
    args, kwargs = swift_run.send.call_args
    assert args[0] == "settings" and args[1] == "[UIAutomation] FAILED — Swift · All"
    assert kwargs["html_report"].startswith(b"<!doctype html>")
    assert "<style" not in kwargs["html_body"]
    folder = _artifacts(swift_run.root)
    assert json.loads((folder / "email-status.json").read_text()) == {"status": "sent"}


@pytest.mark.parametrize("code", [0, 65])
def test_unreadable_bundle_keeps_exit_status_and_still_reports(
    swift_run, monkeypatch, capsys, code
):
    def broken(*_):
        raise subprocess.CalledProcessError(1, ["xcrun"], stderr="private path")

    swift_run.run.return_value = code
    monkeypatch.setattr(swift_runner, "read_test_results", broken)
    assert swift_runner.run_swift([], Path("artifacts"), preview=True) == code
    manifest = _failure_manifest(swift_run.root, "result_bundle", code)
    assert "private path" not in json.dumps(manifest)
    folder = _artifacts(swift_run.root)
    assert "Infrastructure error" in (folder / "report.html").read_text()
    assert "ERROR" in (folder / "email.html").read_text()
    body = (folder / "email.txt").read_text()
    assert "[UIAutomation] ERROR" in body and "Infrastructure error: result_bundle" in body
    assert f"Exit status: {code}" in body
    errors = capsys.readouterr().err
    assert "Unable to read Swift results" in errors and "private path" not in errors


@pytest.mark.parametrize(
    ("failure", "reason", "status"),
    [(OSError("private"), "launch", 127), (KeyboardInterrupt(), "interrupted", 130)],
)
def test_launch_errors_are_recorded_without_parsing_results(
    swift_run, monkeypatch, failure, reason, status
) -> None:
    swift_run.run.side_effect = failure
    read = MagicMock()
    monkeypatch.setattr(swift_runner, "read_test_results", read)
    assert swift_runner.run_swift([], Path("artifacts")) == status
    _failure_manifest(swift_run.root, reason, status)
    read.assert_not_called()


def test_empty_result_bundle_keeps_log_and_records_incomplete_run(swift_run, monkeypatch) -> None:
    def empty(command, log, **kwargs):
        log.write_text("build failed")
        return 65

    swift_run.run.side_effect = empty
    monkeypatch.setattr(swift_runner, "read_test_results", lambda *_: {"testNodes": []})
    assert swift_runner.run_swift([], Path("artifacts"), plan="Smoke") == 65
    manifest = _failure_manifest(swift_run.root, "no_tests", 65)
    assert manifest["xcodebuild_log"] == "xcodebuild.log"
    assert manifest["options"]["plan"] == "Smoke"


def test_delivery_failure_keeps_exit_status_without_leaking_details(swift_run, capsys) -> None:
    swift_run.send.side_effect = RuntimeError("smtp-password-123")
    assert swift_runner.run_swift([], Path("artifacts"), email=True) == 65
    folder = _artifacts(swift_run.root)
    assert json.loads((folder / "email-status.json").read_text()) == {
        "status": "failed",
        "error_type": "RuntimeError",
    }
    assert "smtp-password-123" not in capsys.readouterr().err


def test_oversized_report_is_rebuilt_without_screenshots(swift_run, monkeypatch) -> None:
    shot = swift_run.root / "shot.jpeg"
    shot.write_bytes(b"\xff\xd8" + b"0" * 60_000)
    monkeypatch.setattr(
        swift_runner,
        "export_failure_screenshots",
        lambda *_: {"SettingsTests/testNavigateToGeneral()": shot},
    )
    monkeypatch.setattr(swift_runner, "MAX_HTML_BYTES", 40_000)
    swift_runner.run_swift([], Path("artifacts"))
    assert "data:image" not in (_artifacts(swift_run.root) / "report.html").read_text()


def test_missing_run_script_fails_before_running(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    assert swift_runner.run_swift([], Path("artifacts")) == 127
    assert "repository root" in capsys.readouterr().err
    _failure_manifest(tmp_path, "missing_script", 127)


def test_cli_accepts_both_option_spellings_and_xcodebuild_passthrough(monkeypatch) -> None:
    run = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_swift", run)
    assert (
        cli.main(
            [
                "swift",
                "RemindersTests",
                "--device-name",
                "iPhone 18 Pro",
                "--os",
                "27.2",
                "--run-lifecycle",
                "--diagnostics",
                "--email-preview",
                "--verbose",
                "--",
                "-test-iterations",
                "3",
            ]
        )
        == 0
    )
    args, kwargs = run.call_args
    assert args == (["RemindersTests"], Path("artifacts"))
    assert kwargs == {
        "plan": None,
        "device": "iPhone 18 Pro",
        "os_version": "27.2",
        "udid": None,
        "lifecycle": True,
        "maps_navigation": False,
        "diagnostics": True,
        "email": False,
        "preview": True,
        "email_config": Path("email.local"),
        "extra": ["-test-iterations", "3"],
        "verbose": True,
    }
    with pytest.raises(SystemExit):
        cli.main(["swift", "--email", "--email-preview"])


def test_swift_refuses_to_overlap_a_simulator_run(swift_run, capsys) -> None:
    """Both suites use the same lock before making changes to simulators."""
    with swift_runner.reserve_simulator_pool():
        assert swift_runner.run_swift([], Path("artifacts")) == 1
    swift_run.run.assert_not_called()
    assert "Another UIAutomation run" in capsys.readouterr().err
    _failure_manifest(swift_run.root, "simulator_reservation", 1)


def test_simulators_not_settling_stops_before_xcodebuild(swift_run, monkeypatch, capsys) -> None:
    def not_ready(version):
        raise RuntimeError(f"Simulators still not ready after 600s ({version})")

    monkeypatch.setattr(swift_runner, "wait_for_simulators", not_ready)
    assert (
        swift_runner.run_swift(
            ["SettingsTests"], Path("artifacts"), os_version="27.3", device="Disposable"
        )
        == 1
    )
    manifest = _failure_manifest(swift_run.root, "simulator_setup", 1)
    assert manifest["target"]["device_name"] == "Disposable"
    assert manifest["target"]["platform_version"] == "27.3"
    assert manifest["selection"]["tests"] == ["SettingsTests"]
    assert "not ready after 600s (27.3)" in capsys.readouterr().err
    swift_run.run.assert_not_called()


@pytest.mark.parametrize("flag", ["--lifecycle", "--maps-navigation"])
def test_writable_swift_runs_need_an_explicit_simulator(monkeypatch, capsys, flag):
    run = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_swift", run)
    with pytest.raises(SystemExit):
        cli.main(["swift", flag])
    assert "require an explicit simulator" in capsys.readouterr().err
    run.assert_not_called()
    assert cli.main(["swift", flag, "--udid", "ABC"]) == 0
    assert run.call_args.kwargs["udid"] == "ABC"


@pytest.mark.parametrize("flag", ["--lifecycle", "--maps-navigation"])
def test_swift_script_checks_selection_before_invoking_xcodebuild(tmp_path, flag):
    fake = tmp_path / "xcodebuild"
    fake.write_text(
        '#!/bin/bash\necho "$TEST_RUNNER_UIAUTOMATION_EXPLICIT_SIMULATOR" "$@"\n'
        'echo "lifecycle=${TEST_RUNNER_UIAUTOMATION_RUN_LIFECYCLE:-off}"\n'
    )
    fake.chmod(0o755)
    script = Path(__file__).parents[2] / swift_runner.RUN_SCRIPT

    def invoke(*args):
        return subprocess.run(
            [str(script), *args],
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "UIAUTOMATION_SIMULATOR_WAIT": "0",
                "TEST_RUNNER_UIAUTOMATION_RUN_LIFECYCLE": "1",
            },
            capture_output=True,
            text=True,
            timeout=5,
        )

    refused = invoke(flag)
    assert refused.returncode == 2
    assert "require an explicit simulator" in refused.stderr
    assert invoke(flag, "--device", "   ").returncode == 2
    for option, value in [("--device", "Disposable"), ("--udid", "ABC")]:
        selected = invoke(flag, option, value)
        assert selected.returncode == 0
        assert selected.stdout.startswith("1 test ") and value in selected.stdout
    default = invoke()
    assert "name=iPhone 18 Pro,OS=latest" in default.stdout and "lifecycle=off" in default.stdout
    assert "name=Disposable,OS=27.2" in invoke("--device", "Disposable", "--os", "27.2").stdout

    # With the CLI present, Swift must resolve the same target as Appium.
    selector = tmp_path / "uiautomation"
    selector.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        '  "devices --udid-only") echo LATEST ;;\n'
        '  "devices --udid-only --os 27.2") echo PREVIOUS ;;\n'
        '  "devices --udid-only --device UIAutomation CI") echo NAMED ;;\n'
        "  *) exit 1 ;;\n"
        "esac\n"
    )
    selector.chmod(0o755)
    assert "id=LATEST" in invoke().stdout
    assert "id=PREVIOUS" in invoke("--os", "27.2").stdout
    assert "id=NAMED" in invoke("--device", "UIAutomation CI").stdout
    assert "id=EXACT" in invoke("--udid", "EXACT").stdout
    assert invoke(flag).returncode == 2
    missing = invoke("--device", "Missing")
    assert missing.returncode != 0 and not missing.stdout


def test_runner_waits_for_the_simulators_own_runtime(swift_run, monkeypatch) -> None:
    waited = []
    monkeypatch.setattr(swift_runner, "simulator_version", lambda udid: "27.3")
    monkeypatch.setattr(swift_runner, "wait_for_simulators", waited.append)
    swift_runner.run_swift([], Path("artifacts"), udid="ABC")
    assert waited == ["27.3"]


def test_swift_app_names_become_test_classes(monkeypatch) -> None:
    run = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_swift", run)
    argv = ["swift", "calendar", "MapsTests/testSearch", "--plan", "smoke", "--", "-quiet"]
    assert cli.main(argv) == 0
    assert run.call_args.args[0] == ["CalendarTests", "MapsTests/testSearch"]
    assert run.call_args.kwargs["plan"] == "Smoke"
    assert run.call_args.kwargs["extra"] == ["-quiet"]
