"""Tests for pytest support."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]


ROOT = Path(__file__).resolve().parents[2]


def _run_probe(tmp_path: Path, *options: str) -> subprocess.CompletedProcess[str]:
    probe = tmp_path / "test_color_probe.py"
    probe.write_text(
        "import time, pytest\n"
        "@pytest.fixture\ndef slow_launch(): time.sleep(0.6)\n"
        "def test_failure(): assert False\n"
        "def test_pass_after_failure(slow_launch): assert True\n"
    )
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(ROOT / "pyproject.toml"),
            "-p",
            "uiautomation.pytest_plugin",
            "--color=yes",
            *options,
            str(probe),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )


def test_default_output_names_each_test_under_its_area(tmp_path: Path) -> None:
    """One colored line per test replaces the dots and file paths."""
    result = _run_probe(tmp_path, f"--artifacts-dir={tmp_path / 'artifacts'}")

    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert any(line.endswith("Color probe\x1b[0m") for line in lines)
    failure = next(line for line in lines if "✗ failure" in line)
    passing = next(line for line in lines if "✓ pass after failure" in line)
    assert failure.startswith("\x1b[31m\x1b[1m")
    assert passing.startswith("\x1b[32m") and "\x1b[31m" not in passing
    # The fixture's setup (an app launch, in real runs) counts toward the time shown.
    assert "pass after failure  0.6s" in passing or "pass after failure  0.7s" in passing
    assert "test_color_probe.py ." not in result.stdout


def test_quiet_and_verbose_keep_pytest_output(tmp_path: Path) -> None:
    """-q keeps colored dots; -v keeps pytest's per-test PASSED and FAILED words."""
    quiet = _run_probe(tmp_path, "-q", f"--artifacts-dir={tmp_path / 'artifacts'}")
    progress_line = next(
        line
        for line in quiet.stdout.splitlines()
        if "\x1b[31mF\x1b[0m" in line and "\x1b[32m.\x1b[0m" in line
    )
    assert "\x1b[31m" not in progress_line.split("\x1b[32m.\x1b[0m", 1)[1]

    verbose = _run_probe(tmp_path, "-v", f"--artifacts-dir={tmp_path / 'artifacts'}")
    pass_line = next(
        line for line in verbose.stdout.splitlines() if "test_pass_after_failure " in line
    )
    assert "\x1b[32mPASSED\x1b[0m" in pass_line
    assert "\x1b[31m" not in pass_line


@pytest.fixture
def harness(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    """Run real pytest hooks in a disposable project with no real device."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("HOME", str(pytester.path))
    pytester.makeconftest((ROOT / "conftest.py").read_text())
    pytester.makeini(
        "[pytest]\nmarkers =\n unit\n integration\n diagnostic\n real_device\n journey\n"
    )
    return pytester


@pytest.mark.parametrize("phase", ["setup", "call", "teardown"])
def test_hook_captures_each_failure_phase_without_screenshot_fixture(harness, phase) -> None:
    """Evidence must be collected for all phases without opt-in fixtures."""
    harness.makepyfile(f"""
import pytest
from pathlib import Path
class Driver:
    page_source = "<Application/>"
    def save_screenshot(self, path):
        Path(path).write_bytes(b"fake screenshot")
        return True
@pytest.fixture
def driver():
    return Driver()
@pytest.fixture
def prepared(driver):
    if {phase!r} == "setup":
        raise RuntimeError("setup failed")
    yield
    if {phase!r} == "teardown":
        raise RuntimeError("teardown failed")
def test_sample(prepared):
    if {phase!r} == "call":
        raise RuntimeError("call failed")
""")
    result = harness.runpytest_subprocess("-q")
    assert result.ret == 1
    artifacts = list(harness.path.glob("artifacts/*/*/failure.json"))
    assert len(artifacts) == 1
    assert json.loads(artifacts[0].read_text())["phase"] == phase
    assert artifacts[0].with_name("screen.png").exists()
    assert artifacts[0].with_name("page.xml").exists()


def test_device_tests_are_opt_in(harness) -> None:
    """Policy must take effect before any device fixture can run."""
    harness.makepyfile("""
import pytest
def test_unit():
    pass
@pytest.mark.integration
def test_device():
    raise AssertionError("Device test executed")
""")
    harness.runpytest_subprocess("-q").assert_outcomes(passed=1, deselected=1)


@pytest.mark.parametrize(
    "marker, options, message",
    [
        ("lifecycle", ("--run-lifecycle",), "--run-lifecycle tests use one named simulator"),
        (
            "maps_navigation",
            ("--run-maps-navigation",),
            "--run-maps-navigation tests use one named simulator",
        ),
        (None, ("--udid", "phone"), "Physical devices run serially"),
        (None, ("--appium-server", "http://ci-host:4723"), "start a local Appium per worker"),
    ],
)
def test_parallel_device_runs_reject_serial_only_targets(harness, marker, options, message) -> None:
    """Shared-state tests, physical devices, and remote Appium never run under -n."""
    decorator = f"@pytest.mark.{marker}\n" if marker else ""
    harness.makeini(
        "[pytest]\nmarkers =\n unit\n integration\n diagnostic\n real_device\n journey\n"
        " lifecycle\n maps_navigation\n"
    )
    harness.makepyfile(f"""
import pytest
@pytest.mark.integration
{decorator}def test_device():
    raise AssertionError("Device test executed")
""")
    result = harness.runpytest_subprocess("--run-integration", "-n", "2", "-q", *options)
    assert result.ret != 0
    assert message in result.stdout.str() + result.stderr.str()


def test_parallel_device_tests_without_a_driver_run(harness) -> None:
    """Parallel device runs are allowed; tests that start no session build nothing."""
    harness.makepyfile("""
import pytest
@pytest.mark.integration
@pytest.mark.parametrize("case", range(4))
def test_device(case): pass
""")
    harness.runpytest_subprocess("--run-integration", "-n", "2", "-q").assert_outcomes(passed=4)
    assert not (harness.path / "artifacts" / "wda-derived-data").exists()


def test_diagnostics_require_opt_in_before_fixture_setup(harness: pytest.Pytester) -> None:
    """Enabling integration alone must not run environment observations."""
    harness.makepyfile("""
import pytest
from pathlib import Path
@pytest.fixture
def observation():
    Path("observed").touch()
def test_regular(): pass
@pytest.mark.integration
@pytest.mark.diagnostic
def test_observation(observation): pass
""")
    harness.runpytest_subprocess("--run-integration", "-q").assert_outcomes(passed=1, deselected=1)
    assert not (harness.path / "observed").exists()
    harness.runpytest_subprocess("--run-integration", "--run-diagnostics", "-q").assert_outcomes(
        passed=2
    )
    assert (harness.path / "observed").exists()


def test_settings_setup_failure_captures_before_cleanup(harness) -> None:
    """Register finalizers before setup, keeping UI alive for the failure hook."""
    harness.makepyfile("""
import pytest
from pathlib import Path
class Driver:
    page_source = "<Application/>"
    def save_screenshot(self, path):
        assert Path("actions").read_text() == "terminate,launch,"
        Path(path).write_bytes(b"screen")
        return True
class Launcher:
    def record(self, text):
        with Path("actions").open("a") as stream:
            stream.write(text + ",")
    def terminate(self, app): self.record("terminate")
    def launch(self, app): self.record("launch")
@pytest.fixture
def driver(): return Driver()
@pytest.fixture
def app_launcher(): return Launcher()
@pytest.fixture(autouse=True)
def fail_home(monkeypatch):
    from uiautomation.pages.settings import SettingsHomePage
    def fail(self): raise RuntimeError("home missing")
    monkeypatch.setattr(SettingsHomePage, "assert_home_visually_ready", fail)
def test_sample(settings_app): pass
""")
    harness.runpytest_subprocess("-q").assert_outcomes(errors=1)
    assert (harness.path / "actions").read_text() == "terminate,launch,terminate,"
    assert list(harness.path.glob("artifacts/*/*/screen.png"))


def test_wifi_restores_initial_state_after_enable_failure(harness) -> None:
    """Restoration must run even when mutation fails before the test finishes."""
    harness.makepyfile("""
import pytest
from pathlib import Path
class Wifi:
    def is_wifi_enabled(self): return False
    def enable_wifi(self): raise RuntimeError("enable failed")
    def disable_wifi(self): Path("restored").touch()
class Settings:
    def go_to_wifi(self): return Wifi()
@pytest.fixture
def settings_app(): return Settings()
@pytest.fixture
def is_simulator(): return False
def test_sample(restored_wifi): restored_wifi.enable_wifi()
""")
    harness.runpytest_subprocess("-q").assert_outcomes(failed=1)
    assert (harness.path / "restored").exists()


def test_headless_configuration_avoids_simulator_window(harness) -> None:
    """Headless mode should preserve boot/reset behavior while disabling the GUI."""
    harness.makepyfile("""
import pytest
from uiautomation.drivers.ios_driver import IOSDriver
from uiautomation.utils.simulator_control import SimulatorDevice
@pytest.fixture(scope="session", autouse=True)
def available():
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("uiautomation.utils.simulator_control.list_available_simulators", lambda: [
            SimulatorDevice("iPhone", "test-id", "26.4", "Shutdown", True)
        ])
        yield
def test_configuration(driver_config):
    assert driver_config.open_simulator_app is False
    assert driver_config.auto_boot_simulator is True
    assert driver_config.reset_simulator_state is True
    assert IOSDriver(driver_config)._build_options().to_capabilities()["appium:isHeadless"] is True
""")
    harness.runpytest_subprocess(
        "--headless-simulator", "--device-name", "iPhone", "--platform-version", "26.4", "-q"
    ).assert_outcomes(passed=1)


def test_real_device_skip_precedes_fixture_setup(harness) -> None:
    """Unsupported targets must not run any device fixture."""
    harness.makepyfile("""
import pytest
from pathlib import Path
@pytest.fixture
def hardware():
    Path("started").touch()
@pytest.mark.real_device(reason="Radio requires hardware")
def test_radio(hardware): pass
""")
    harness.runpytest_subprocess("-q").assert_outcomes(skipped=1)
    assert not (harness.path / "started").exists()
    manifest = json.loads(next(harness.path.glob("artifacts/*/run.json")).read_text())
    assert manifest["results"][0]["note"] == "Requires a physical iOS device."
    harness.runpytest_subprocess("--udid", "physical-id", "-q").assert_outcomes(passed=1)
    assert (harness.path / "started").exists()


@pytest.mark.parametrize(
    "marker, option", [("lifecycle", "--lifecycle"), ("maps_navigation", "--maps-navigation")]
)
def test_skip_notes_use_fixed_text_for_disabled_options(harness, marker, option):
    harness.makepyfile(f"""
import pytest
@pytest.mark.{marker}
def test_simulator_only():
    pytest.skip("private detail")
""")
    harness.runpytest_subprocess("-q", "-o", f"markers={marker}").assert_outcomes(skipped=1)
    manifest = json.loads(next(harness.path.glob("artifacts/*/run.json")).read_text())
    skipped = next(row for row in manifest["results"] if row["outcome"] == "skipped")
    assert skipped["note"] == f"Requires {option} on a named simulator."


def test_html_report_links_artifacts_and_manifest_records_failure(harness) -> None:
    """Exercise report hooks with an actual pytest-html report and failed test."""
    harness.makepyfile("""
import pytest
from pathlib import Path
class Driver:
    capabilities = {"deviceName": "Test iPhone", "platformVersion": "27.0", "udid": "secret-id"}
    page_source = "<Application/>"
    def save_screenshot(self, path):
        Path(path).write_bytes(b"screen")
        return True
@pytest.fixture
def driver(): return Driver()
def test_sample(driver): assert False, "intentional failure"
""")
    harness.runpytest_subprocess(
        "-q", "--html=reports/tests.html", "--self-contained-html", "--junitxml=reports/tests.xml"
    ).assert_outcomes(failed=1)
    manifest_path = next(harness.path.glob("artifacts/*/run.json"))
    manifest = json.loads(manifest_path.read_text())
    assert manifest["summary"] == {"failed": 1}
    assert manifest["target"]["device_name"] == "Test iPhone"
    assert manifest["target"]["platform_version"] == "27.0"
    assert "secret-id" not in manifest_path.read_text()
    assert manifest["results"][1]["artifacts"]
    assert manifest["results"][1]["note"] == "AssertionError"
    assert "intentional failure" not in manifest_path.read_text()
    html = (harness.path / "reports/tests.html").read_text()
    assert "../artifacts/" in html
    assert "screen.png" in html and "page.xml" in html and "failure.json" in html
    assert (harness.path / "reports/tests.xml").exists()


def test_parallel_unit_manifest_aggregates_worker_results(harness) -> None:
    """The controller's manifest includes every worker's result."""
    harness.makepyfile("""
def test_one(): pass
def test_two(): pass
""")
    harness.runpytest_subprocess("-q", "-n", "2").assert_outcomes(passed=2)
    manifests = [json.loads(path.read_text()) for path in harness.path.glob("artifacts/*/run.json")]
    controller = next(manifest for manifest in manifests if manifest["worker"] is None)
    assert controller["summary"] == {"passed": 2}
    assert len(controller["results"]) == 6
    assert controller["selection"]["collected_cases"] == 2
    assert len(controller["selection"]["tests"]) == 2


def test_crash_context_includes_fixture_setup_time(harness: pytest.Pytester) -> None:
    """A failure hook passes app, target, and setup start to crash capture."""
    harness.makepyfile("""
import json
import pytest
from time import time
class Driver:
    capabilities = {"udid": "00000000-0000-0000-0000-000000000001"}
    page_source = "<Application/>"
    def save_screenshot(self, path): return False
@pytest.fixture
def driver(monkeypatch):
    setup_time = time()
    def capture(destination, udid, bundle, since):
        assert since <= setup_time
        (destination / "crash-context.json").write_text(json.dumps([udid, bundle]))
        return []
    monkeypatch.setattr("uiautomation.utils.failure_artifacts.collect_simulator_crashes", capture)
    return Driver()
@pytest.mark.calendar
def test_failure(driver): assert False
""")
    harness.runpytest_subprocess("-q", "-o", "markers=calendar").assert_outcomes(failed=1)
    artifact = next(harness.path.glob("artifacts/*/*/crash-context.json"))
    assert json.loads(artifact.read_text()) == [
        "00000000-0000-0000-0000-000000000001",
        "com.apple.mobilecal",
    ]


_FAILING_WITH_SCREEN = """
import pytest
from pathlib import Path
class Driver:
    page_source = "<Application/>"
    def save_screenshot(self, path):
        Path(path).write_bytes(b"\\x89PNG" + b"0" * {size})
        return True
@pytest.fixture
def driver(): return Driver()
def test_broken(driver): assert False
"""


def test_failure_artifacts_are_listed_after_the_run(harness) -> None:
    """The end of the run names each failure's screenshot and page source."""
    harness.makepyfile(_FAILING_WITH_SCREEN.format(size=10))
    result = harness.runpytest_subprocess("-q")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*= Failure artifacts =*",
            "test_failure_artifacts_are_listed_after_the_run.py::test_broken (call)",
            "  screen.png   */screen.png",
            "  page.xml     */page.xml",
            "  failure.json */failure.json",
        ]
    )


def test_passing_run_has_no_failure_artifact_section(harness) -> None:
    harness.makepyfile("def test_ok(): pass")
    assert "Failure artifacts" not in harness.runpytest_subprocess("-q").stdout.str()


@pytest.mark.parametrize("size, embedded", [(10, True), (3 * 1024 * 1024, False)])
def test_html_report_embeds_only_small_screenshots(harness, size: int, embedded: bool) -> None:
    """Self-contained reports show the screen inline; large ones keep just the links."""
    harness.makepyfile(_FAILING_WITH_SCREEN.format(size=size))
    harness.runpytest_subprocess(
        "-q", "--html", "report.html", "--self-contained-html"
    ).assert_outcomes(failed=1)
    html = (harness.path / "report.html").read_text()
    assert ("data:image/png;base64," in html) is embedded
    assert "screen.png" in html and "page.xml" in html


@pytest.mark.parametrize("fixture", ["ios_driver", "maps_home"])
def test_session_start_gets_extra_time_once(harness, fixture: str) -> None:
    """Only the first test to start the shared session gets the start-up budget."""
    harness.makepyfile(f"""
import time, pytest
from uiautomation.plugins.state import SESSION_STARTING
@pytest.fixture(scope="session")
def {fixture}(request):
    request.config.stash[SESSION_STARTING] = True
    time.sleep(2)
def test_first({fixture}): pass
def test_second({fixture}): time.sleep(2)
""")
    result = harness.runpytest_subprocess("--timeout=1", "-q")
    result.assert_outcomes(passed=1, failed=1)
    output = result.stdout.str()
    assert "_ test_second _" in output and "Timeout (>1.0s)" in output


def test_parallel_device_runs_use_workstealing(harness) -> None:
    """Default load chunks can strand every slow device test on one worker."""
    harness.makeconftest(
        (ROOT / "conftest.py").read_text() + "\ndef pytest_sessionstart(session):\n"
        "    if not hasattr(session.config, 'workerinput'):\n"
        "        print('DIST=' + session.config.option.dist)\n"
    )
    harness.makepyfile("def test_unit(): pass")
    output = harness.runpytest_subprocess("--run-integration", "-n", "2", "-s").stdout.str()
    assert "DIST=worksteal" in output
    unit_only = harness.runpytest_subprocess("-n", "2", "-s").stdout.str()
    assert "DIST=load" in unit_only


def test_display_settings_reject_physical_devices(harness) -> None:
    harness.makepyfile("def test_unit(): pass")
    result = harness.runpytest_subprocess("--udid", "phone", "--appearance", "dark")
    assert result.ret != 0
    assert "need a simulator" in result.stdout.str() + result.stderr.str()


def test_manifest_records_display_settings(harness) -> None:
    harness.makepyfile("def test_unit(): pass")
    harness.runpytest_subprocess("--appearance", "dark", "-q").assert_outcomes(passed=1)
    (manifest,) = harness.path.glob("artifacts/*/run.json")
    assert json.loads(manifest.read_text())["options"]["appearance"] == "dark"


def test_timeout_during_failure_capture_fails_one_test_not_the_run(harness) -> None:
    """A screenshot that hangs past pytest-timeout must not abort the session."""
    harness.makepyfile("""
import time
import pytest
from pathlib import Path
class Driver:
    page_source = "<Application/>"
    def save_screenshot(self, path):
        time.sleep(30)
        return True
@pytest.fixture
def driver(): return Driver()
def test_hangs_in_capture(driver): assert False, "intentional failure"
def test_runs_afterwards(): pass
""")
    result = harness.runpytest_subprocess("-q", "-p", "no:randomly", "--timeout=2")
    assert "INTERNALERROR" not in result.stdout.str() + result.stderr.str()
    result.assert_outcomes(failed=1, passed=1)
    (failure,) = harness.path.glob("artifacts/*/*/failure.json")
    details = json.loads(failure.read_text())
    assert "intentional failure" in details["failure"]
    assert details["capture_errors"][0] == "Device capture interrupted by the test timeout"
    # The hung device is not asked for anything else once the timeout fires.
    assert not failure.with_name("page.xml").exists()


def test_app_option_keeps_only_that_apps_tests(harness) -> None:
    harness.makepyfile(
        test_maps="def test_search(): pass",
        test_calendar="def test_tap_today(): pass",
        test_locator_health="def test_maps_home_locators(): pass\ndef test_calendar_home_locators(): pass",
    )
    harness.runpytest_subprocess("--app", "maps", "-q").assert_outcomes(passed=2, deselected=2)


def test_remote_simulator_rejected_before_reserving_local_resources(harness) -> None:
    harness.makepyfile("def test_sample(): pass")
    result = harness.runpytest_subprocess(
        "--run-integration", "--appium-server", "http://ci.invalid:4723", "-q"
    )
    assert result.ret == 4
    assert "Remote Appium requires --udid" in result.stderr.str()
    assert not (harness.path / "Library/Caches/UIAutomation/simulators.lock").exists()


@pytest.mark.parametrize("workers", ["0", "1"])
def test_durations_survive_failed_setup_and_workers(harness, workers) -> None:
    harness.makepyfile("""
import pytest
from uiautomation.plugins.timing import measure
@pytest.fixture
def broken():
    with measure("launch"):
        raise RuntimeError("cannot launch")
def test_launch(broken): pass
def test_ok():
    with measure("readiness"): pass
""")
    harness.runpytest_subprocess("-q", "-n", workers).assert_outcomes(passed=1, errors=1)
    runs = [json.loads(f.read_text()) for f in harness.path.glob("artifacts/*/run.json")]
    phases = next(r["results"] for r in runs if r["worker"] is None)
    recorded = {r["phase"]: r["operation_seconds"] for r in phases if "operation_seconds" in r}
    assert set(recorded) == {"setup", "call"}
    assert set(recorded["setup"]) == {"launch"}
    assert set(recorded["call"]) == {"readiness"}
    assert recorded["setup"]["launch"] >= 0
