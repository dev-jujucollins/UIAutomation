"""Tests for simulator control."""

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from uiautomation.utils import simulator_control as simulators
from uiautomation.utils.simulator_control import (
    SimulatorDevice,
    find_simulator,
    get_preferred_simulator,
    reset_simulator_app_state,
)


@pytest.mark.parametrize("selection", ["environment", "bundle", "xcode-select"])
def test_device_hub_uses_selected_xcode(tmp_path: Path, monkeypatch, selection: str) -> None:
    developer = tmp_path / "Selected Xcode.app" / "Contents" / "Developer"
    hub = developer.parent / "Applications" / "DeviceHub.app"
    hub.mkdir(parents=True)
    monkeypatch.delenv("DEVELOPER_DIR", raising=False)
    if selection != "xcode-select":
        monkeypatch.setenv(
            "DEVELOPER_DIR", str(developer.parent.parent if selection == "bundle" else developer)
        )
    with patch.object(simulators.subprocess, "run") as run:
        run.return_value.stdout = f"{developer}\n"
        simulators.open_simulator_app("device&other=value")
    assert run.call_count == (2 if selection == "xcode-select" else 1)
    if selection == "xcode-select":
        assert run.call_args_list[0].args[0] == ["xcode-select", "-p"]
    run.assert_called_with(
        ["open", "-a", str(hub), "devices:///manage/select?id=device%26other%3Dvalue"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert all(call.kwargs["timeout"] == 30 for call in run.call_args_list)


def test_missing_device_hub_reports_selected_path(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DEVELOPER_DIR", str(tmp_path / "Contents" / "Developer"))
    with patch.object(simulators.subprocess, "run") as run:
        with pytest.raises(RuntimeError, match="Device Hub not found.*Select Xcode 27"):
            simulators.open_simulator_app("device")
    run.assert_not_called()


def test_device_hub_launch_failure_propagates(tmp_path: Path, monkeypatch) -> None:
    developer = tmp_path / "Contents" / "Developer"
    (developer.parent / "Applications" / "DeviceHub.app").mkdir(parents=True)
    monkeypatch.setenv("DEVELOPER_DIR", str(developer))
    with patch.object(
        simulators.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "open")
    ):
        with pytest.raises(subprocess.CalledProcessError):
            simulators.open_simulator_app("device")


@pytest.mark.parametrize(
    ("runtime", "expected"),
    [
        ("com.apple.CoreSimulator.SimRuntime.iOS-27-0", "27.0"),
        ("com.apple.CoreSimulator.SimRuntime.iOS-27-2-iPhone19-4", "27.2"),
        ("iOS 27.2", "27.2"),
        ("com.apple.CoreSimulator.SimRuntime.watchOS-12-0", None),
        ("com.apple.CoreSimulator.SimRuntime.iOS-beta", None),
    ],
)
def test_runtime_version_ignores_hardware_suffix(runtime: str, expected: str | None) -> None:
    """Device-specific runtimes report the plain iOS version."""
    assert simulators._runtime_version(runtime) == expected


def test_find_simulator_matches_exact_device_and_version() -> None:
    """Simulator lookup should require exact name and iOS version."""
    simulators = [
        SimulatorDevice("iPhone 16 Pro", "one", "18.5", "Shutdown", True),
        SimulatorDevice("iPhone 17 Pro", "two", "26.2", "Shutdown", True),
    ]
    with patch(
        "uiautomation.utils.simulator_control.list_available_simulators", return_value=simulators
    ):
        simulator = find_simulator("iPhone 16 Pro", "18.5")

    assert simulator == simulators[0]


def test_reset_simulator_app_state_terminates_and_resets_privacy() -> None:
    """Simulator reset should remove manual app and permission state."""
    with patch("uiautomation.utils.simulator_control.subprocess.run") as subprocess_run:
        reset_simulator_app_state("sim-udid", bundle_ids=("com.example.App",))

    subprocess_run.assert_any_call(
        ["xcrun", "simctl", "terminate", "sim-udid", "com.example.App"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    subprocess_run.assert_any_call(
        ["xcrun", "simctl", "privacy", "sim-udid", "reset", "all", "com.example.App"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_get_preferred_simulator_uses_ranked_choice() -> None:
    """Preferred simulator should follow explicit project ranking."""
    simulators = [
        SimulatorDevice("iPhone 17 Pro", "three", "26.4", "Shutdown", True),
        SimulatorDevice("iPhone 17 Pro", "two", "26.2", "Shutdown", True),
        SimulatorDevice("iPhone 16 Pro", "one", "18.5", "Shutdown", True),
    ]
    with patch(
        "uiautomation.utils.simulator_control.list_available_simulators", return_value=simulators
    ):
        simulator = get_preferred_simulator()

    assert simulator == simulators[0]


@pytest.mark.parametrize(
    "name, version, expected",
    [
        (None, None, "pro"),
        ("iPhone Duo", None, "duo"),
        (None, "27.1", "duo"),
    ],
)
def test_iphone_18_pro_preferred_over_newer_duo(
    name: str | None, version: str | None, expected: str
) -> None:
    """Default to iPhone 18 Pro while respecting explicit target overrides."""
    devices = [
        SimulatorDevice("iPhone Duo", "duo", "27.1", "Booted", True),
        SimulatorDevice("iPhone 17 Pro", "old", "26.4", "Shutdown", True),
        SimulatorDevice("iPhone 18 Pro Max", "max", "27.0", "Shutdown", True),
        SimulatorDevice("iPhone 18 Pro", "pro", "27.0", "Shutdown", True),
    ]
    with patch.object(simulators, "list_available_simulators", return_value=devices):
        assert get_preferred_simulator(name, version).udid == expected


def test_privacy_reset_failure_is_not_silenced() -> None:
    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "privacy" in command:
            assert kwargs["check"] is True
            raise subprocess.CalledProcessError(1, command)
        return subprocess.CompletedProcess(command, 1)

    with patch("uiautomation.utils.simulator_control.subprocess.run", side_effect=run):
        with pytest.raises(subprocess.CalledProcessError):
            reset_simulator_app_state("sim-id")


DEVICES = [
    simulators.SimulatorDevice("iPhone 16 Pro", "a", "18.5", "Shutdown", True),
    simulators.SimulatorDevice("Custom Phone", "b", "26.2", "Booted", True),
    simulators.SimulatorDevice("Custom Phone", "c", "26.4", "Shutdown", False),
]


@pytest.mark.parametrize(
    "name, version, expected",
    [
        (None, None, "a"),
        ("Custom Phone", None, "b"),
        (None, "26.2", "b"),
        ("Custom Phone", "26.2", "b"),
    ],
)
def test_target_constraints_are_resolved_together(name, version, expected) -> None:
    with patch.object(simulators, "list_available_simulators", return_value=DEVICES):
        assert simulators.get_preferred_simulator(name, version).udid == expected


@pytest.mark.parametrize(
    "name, version", [("missing", None), ("Custom Phone", "18.5"), (None, "26.4")]
)
def test_mismatches_list_available_targets(name, version) -> None:
    with patch.object(simulators, "list_available_simulators", return_value=DEVICES):
        with pytest.raises(RuntimeError, match="Available:.*Custom Phone.*26.2"):
            simulators.get_preferred_simulator(name, version)


def test_empty_inventory_is_actionable() -> None:
    with patch.object(simulators, "list_available_simulators", return_value=[]):
        with pytest.raises(RuntimeError, match="Available: none"):
            simulators.get_preferred_simulator()


@pytest.mark.parametrize(
    "operation, args, timeouts",
    [
        (simulators.boot_simulator, ("id",), [30, 120]),
        (simulators.shutdown_simulator, ("id",), [30]),
        (simulators.reset_simulator_app_state, ("id", ("app",)), [30, 30, 30, 30, 30, 30]),
    ],
)
def test_simulator_commands_have_bounded_timeouts(operation, args, timeouts) -> None:
    with patch.object(simulators.subprocess, "run") as run:
        operation(*args)
    assert [call.kwargs["timeout"] for call in run.call_args_list] == timeouts


def test_inventory_timeout_propagates_instead_of_selecting_fallback() -> None:
    with patch.object(
        simulators.subprocess, "run", side_effect=subprocess.TimeoutExpired("simctl", 30)
    ) as run:
        with pytest.raises(subprocess.TimeoutExpired):
            simulators.get_preferred_simulator()
    assert run.call_args.kwargs["timeout"] == 30


def test_preferred_name_breaks_ties_on_newest_runtime() -> None:
    """A newer point runtime should still pick a preferred model, not the alphabetical max."""
    devices = [
        SimulatorDevice("iPhone Air", "air", "27.3", "Shutdown", True),
        SimulatorDevice("iPhone 18 Pro Max", "max", "27.3", "Shutdown", True),
        SimulatorDevice("iPhone 18 Pro", "pro", "27.3", "Shutdown", True),
        SimulatorDevice("iPhone 17 Pro", "old", "26.4", "Shutdown", True),
    ]
    with patch.object(simulators, "list_available_simulators", return_value=devices):
        assert get_preferred_simulator().udid == "pro"


def test_latest_runtime_beats_older_booted_model() -> None:
    """Shutdown devices on newer iOS outrank booted older versions."""
    devices = [
        SimulatorDevice("iPhone 17 Pro", "old", "26.4", "Booted", True),
        SimulatorDevice("iPhone 18 Pro", "pro", "27.3", "Shutdown", True),
    ]
    with patch.object(simulators, "list_available_simulators", return_value=devices):
        assert get_preferred_simulator().udid == "pro"


@pytest.mark.parametrize("name", [None, "iPhone 18 Pro"])
def test_latest_runtime_wins_and_explicit_version_is_exact(name) -> None:
    devices = [
        SimulatorDevice("iPhone 18 Pro", "newer", "27.3", "Shutdown", True),
        SimulatorDevice("iPhone 18 Pro", "old", "27.2", "Booted", True),
        SimulatorDevice("iPhone 18 Pro", "gone", "28.0", "Shutdown", False),
    ]
    assert simulators.select_simulator(devices, name)[0].udid == "newer"
    assert simulators.select_simulator(devices, name, "27.2")[0].udid == "old"
    devices.append(SimulatorDevice("iPhone 18 Pro", "next", "27.10", "Shutdown", True))
    assert simulators.select_simulator(devices, name)[0].udid == "next"


def test_latest_eligible_runtime_beats_model_priority() -> None:
    devices = [
        SimulatorDevice("iPhone 18 Pro", "pro", "27.2", "Booted", True),
        SimulatorDevice("iPhone 17 Pro", "new", "27.3", "Shutdown", True),
        SimulatorDevice("UIAutomation Worker 1", "worker", "28.0", "Booted", True),
        SimulatorDevice("UIAutomation CI", "ci", "28.0", "Shutdown", True),
    ]
    assert simulators.select_simulator(devices)[0].udid == "new"
    assert simulators.select_simulator(devices, "iPhone 18 Pro")[0].udid == "pro"
    assert simulators.select_simulator(devices, "UIAutomation CI")[0].udid == "ci"


def test_reset_denies_contacts_after_privacy_reset() -> None:
    """Contacts denial must outlive the privacy reset so iOS 27 never stages the prompt."""
    with patch("uiautomation.utils.simulator_control.subprocess.run") as subprocess_run:
        reset_simulator_app_state("sim-udid", bundle_ids=("com.apple.mobilecal",))

    commands = [call.args[0] for call in subprocess_run.call_args_list]
    reset = commands.index(
        ["xcrun", "simctl", "privacy", "sim-udid", "reset", "all", "com.apple.mobilecal"]
    )
    for bundle_id in simulators.CONTACTS_DENIED_BUNDLE_IDS:
        revoke = ["xcrun", "simctl", "privacy", "sim-udid", "revoke", "contacts", bundle_id]
        assert commands.index(revoke) > reset


@pytest.mark.parametrize(
    "name, version, expected, reason",
    [
        (None, None, "pro", "newest matching runtime, highest-ranked preferred model"),
        ("iPhone Air", None, "air", "matches --device-name, newest matching runtime"),
        (
            "iPhone 17 Pro",
            "26.4",
            "old",
            "matches --device-name and --platform-version",
        ),
    ],
)
def test_selection_explains_its_choice(name, version, expected, reason) -> None:
    devices = [
        SimulatorDevice("iPhone Air", "air", "27.3", "Booted", True),
        SimulatorDevice("iPhone 18 Pro", "pro", "27.3", "Shutdown", True),
        SimulatorDevice("iPhone 17 Pro", "old", "26.4", "Shutdown", True),
    ]
    chosen, why = simulators.select_simulator(devices, name, version)
    assert (chosen.udid, why) == (expected, reason)


def test_selection_falls_back_to_available_custom_model() -> None:
    devices = [SimulatorDevice("Custom Phone", "c", "27.2", "Shutdown", True)]
    assert simulators.select_simulator(devices)[1] == ("newest matching runtime")
