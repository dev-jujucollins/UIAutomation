"""Helpers for discovering and preparing iOS simulators."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path
from typing import TextIO
from urllib.parse import quote

DEFAULT_WDA_DERIVED_DATA = "artifacts/wda-derived-data"

PREFERRED_MODELS = ("iPhone 18 Pro", "iPhone 17 Pro", "iPhone 16 Pro", "iPhone 15")

DEFAULT_RESET_BUNDLE_IDS: tuple[str, ...] = (
    "com.apple.Preferences",
    "com.apple.mobilecal",
)

# iOS 27 asks Calendar, Maps, Reminders, and Photos for contacts through deferred system prompts that can
# surface over any app mid-run. A recorded denial keeps the prompt from appearing.
CONTACTS_DENIED_BUNDLE_IDS: tuple[str, ...] = (
    "com.apple.mobilecal",
    "com.apple.Maps",
    "com.apple.reminders",
    "com.apple.mobileslideshow",
)


def reserve_simulator_pool() -> TextIO:
    """Hold the shared simulator pool until the caller closes the returned file."""
    import fcntl

    path = Path.home() / "Library" / "Caches" / "UIAutomation" / "simulators.lock"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = path.open("a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            raise
        return lock
    except BlockingIOError as error:
        raise BlockingIOError(
            "Another UIAutomation run is using the local simulators. Wait for it to finish."
        ) from error
    except OSError as error:
        raise OSError(f"Cannot reserve local simulators: {error}") from error


@dataclass(frozen=True)
class SimulatorDevice:
    """Available iOS simulator device."""

    name: str
    udid: str
    platform_version: str
    state: str
    is_available: bool
    # simctl identifiers, needed to create a matching worker simulator.
    runtime_id: str = ""
    device_type_id: str = ""


def _runtime_version(runtime_name: str) -> str | None:
    """Extract iOS version from runtime name.

    Device-specific runtimes append a hardware suffix
    (``iOS-27-2-iPhone19-4``); only the leading numeric parts are the version.
    """
    prefix = "com.apple.CoreSimulator.SimRuntime.iOS-"
    if runtime_name.startswith(prefix):
        parts = runtime_name.removeprefix(prefix).split("-")
    elif runtime_name.startswith("iOS "):
        parts = runtime_name.removeprefix("iOS ").split(".")
    else:
        return None
    version = ".".join(takewhile(str.isdigit, parts))
    return version or None


def list_available_simulators() -> list[SimulatorDevice]:
    """Return all available iPhone simulators."""
    result = subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "list", "devices", "available", "-j"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    payload = json.loads(result.stdout)
    simulators: list[SimulatorDevice] = []

    for runtime_name, devices in payload.get("devices", {}).items():
        platform_version = _runtime_version(runtime_name)
        if platform_version is None:
            continue

        for device in devices:
            if device.get("deviceTypeIdentifier", "").startswith(
                "com.apple.CoreSimulator.SimDeviceType.iPhone"
            ) or device.get("name", "").startswith("iPhone"):
                simulators.append(
                    SimulatorDevice(
                        name=device["name"],
                        udid=device["udid"],
                        platform_version=platform_version,
                        state=device["state"],
                        is_available=device.get("isAvailable", True),
                        runtime_id=runtime_name,
                        device_type_id=device.get("deviceTypeIdentifier", ""),
                    )
                )

    return simulators


def find_simulator(device_name: str, platform_version: str) -> SimulatorDevice | None:
    """Find exact simulator match."""
    for simulator in list_available_simulators():
        if (
            simulator.is_available
            and simulator.name == device_name
            and simulator.platform_version == platform_version
        ):
            return simulator
    return None


def get_preferred_simulator(
    device_name: str | None = None, platform_version: str | None = None
) -> SimulatorDevice:
    """Rank available simulators after applying all explicit target constraints."""
    return select_simulator(list_available_simulators(), device_name, platform_version)[0]


def select_simulator(
    devices: list[SimulatorDevice],
    device_name: str | None = None,
    platform_version: str | None = None,
) -> tuple[SimulatorDevice, str]:
    """Pick the run target from ``devices`` and say why it won.

    Raises:
        RuntimeError: If no available simulator satisfies the constraints.
    """
    available = [device for device in devices if device.is_available]
    simulators = [
        device
        for device in available
        if (device_name is None or device.name == device_name)
        and (platform_version is None or device.platform_version == platform_version)
        # Parallel-run workers are never a default target.
        and (device_name is not None or not device.name.startswith(WORKER_PREFIX))
    ]
    if not simulators:
        choices = ", ".join(
            sorted({f"{device.name} (iOS {device.platform_version})" for device in available})
        )
        raise RuntimeError(
            f"No available simulator matches name={device_name!r}, iOS={platform_version!r}. "
            f"Available: {choices or 'none'}."
        )
    # Prefer regular phones over unsupported Duo and custom project devices.
    # Exact filters still allow targeting any of these explicitly.
    if device_name is None:
        phones = [
            device
            for device in simulators
            if device.name.startswith("iPhone ") and device.name != "iPhone Duo"
        ]
        simulators = phones or simulators

    newest = max(map(version_key, simulators))
    candidates = [device for device in simulators if version_key(device) == newest]
    reason = "newest matching runtime" if platform_version is None else "matches --platform-version"
    if device_name is not None:
        reason = (
            "matches --device-name and --platform-version"
            if platform_version
            else "matches --device-name, newest matching runtime"
        )
    else:
        for model in PREFERRED_MODELS:
            matches = [device for device in candidates if device.name == model]
            if matches:
                candidates = matches
                reason += ", highest-ranked preferred model"
                break
    return min(candidates, key=lambda device: (device.name, device.udid)), reason


def version_key(device: SimulatorDevice) -> tuple[int, ...]:
    """Order runtimes numerically so 27.10 sorts after 27.2."""
    return tuple(int(part) for part in device.platform_version.split("."))


WORKER_PREFIX = "UIAutomation Worker "


def worker_simulator_name(base: SimulatorDevice, slot: int) -> str:
    """Name a worker by slot, model, and runtime so different targets never share one."""
    return f"{WORKER_PREFIX}{slot} – {base.name} {base.platform_version}"


def ensure_worker_simulator(base: SimulatorDevice, slot: int) -> SimulatorDevice:
    """Return this slot's simulator of the same model and runtime, creating it once.

    Workers are kept between runs: a new simulator's first boot takes about 40 s and
    re-runs every app's first-launch onboarding, while a reboot takes a few seconds.
    """
    name = worker_simulator_name(base, slot)
    for device in list_available_simulators():
        if device.is_available and device.name == name and device.runtime_id == base.runtime_id:
            return device
    if not base.device_type_id or not base.runtime_id:
        raise RuntimeError(f"Cannot create a worker for {base.name}: simctl identifiers unknown.")
    udid = subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "create", name, base.device_type_id, base.runtime_id],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()
    return SimulatorDevice(
        name, udid, base.platform_version, "Shutdown", True, base.runtime_id, base.device_type_id
    )


def boot_worker_simulator(base: SimulatorDevice, slot: int) -> SimulatorDevice:
    """Boot this slot's worker, recreating it if it cannot boot.

    Workers are disposable copies; an interrupted WebDriverAgent install can leave one
    that never finishes booting.
    """
    worker = ensure_worker_simulator(base, slot)
    stop_stray_wda(worker.udid)
    try:
        boot_simulator(worker.udid)
        return worker
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        subprocess.run(  # noqa: S603
            ["xcrun", "simctl", "shutdown", worker.udid],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        subprocess.run(  # noqa: S603
            ["xcrun", "simctl", "delete", worker.udid],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
    worker = ensure_worker_simulator(base, slot)
    boot_simulator(worker.udid)
    return worker


def stop_stray_wda(udid: str) -> None:
    """Stop this checkout's stale WebDriverAgent sessions for the exact simulator.

    When a session start is interrupted, its ``xcodebuild test-without-building`` outlives
    Appium and holds the device, so later ``simctl`` calls hang. Appium only clears these
    when its next session starts, after our simulator reset has already blocked.
    """
    if udid:
        _stop_wda(Path(DEFAULT_WDA_DERIVED_DATA).resolve(), udid=udid)


def stop_wda_using(derived_data: Path) -> list[int]:
    """Stop WebDriverAgent ``xcodebuild`` runs built into this folder, on any simulator.

    Serial runs share one build folder and WebDriverAgent's default port, 8100. A run left
    on another simulator keeps the port, so the next session's WebDriverAgent cannot start.
    Parallel workers each have their own folder and port, so they are left alone.

    Returns:
        Process IDs that were signalled.
    """
    return _stop_wda(derived_data)


def _stop_wda(derived_data: Path, *, udid: str | None = None) -> list[int]:
    """Signal only WDA test sessions using our build and, if supplied, our device."""
    # Ask macOS for the executable name separately. Xcode's path can contain spaces,
    # and a shell or editor may mention a complete xcodebuild command in its args.
    listing = subprocess.run(  # noqa: S603
        ["ps", "-xwwo", "pid=,ucomm=,command="],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    # Only device-specific cleanup may search our other slots. Folder cleanup
    # handles the shared serial port and must leave every worker alone.
    suffix = r"(?:-slot\d+)?" if udid is not None else ""
    folder = re.compile(
        rf" -derivedDataPath {re.escape(str(derived_data))}{suffix}"
        r"(?=$| -| test-without-building(?: |$)| [A-Z_][A-Z0-9_]*=)"
    )
    stopped = []
    for line in listing.stdout.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) != 3 or not fields[0].isdigit():
            continue
        pid, executable, command = fields
        if executable != "xcodebuild":
            continue
        if " test-without-building " not in command + " " or not folder.search(command):
            continue
        if not re.search(r" -project (?:(?:(?! -).)+/)?WebDriverAgent\.xcodeproj(?: |$)", command):
            continue
        if udid is not None and not re.search(rf"[ ,]id={re.escape(udid)}(?:[ ,]|$)", command):
            continue
        try:
            os.kill(int(pid), signal.SIGTERM)
        except ProcessLookupError:
            continue
        stopped.append(int(pid))
    return stopped


def boot_simulator(udid: str) -> None:
    """Boot simulator if needed and wait until fully started."""
    subprocess.run(
        ["xcrun", "simctl", "boot", udid],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )  # noqa: S603
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "bootstatus", udid, "-b"],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )


def shutdown_simulator(udid: str) -> None:
    """Shut down a running simulator, reporting failures to the caller."""
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "shutdown", udid],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def reset_simulator_app_state(
    udid: str,
    bundle_ids: tuple[str, ...] = DEFAULT_RESET_BUNDLE_IDS,
) -> None:
    """Terminate apps, reset permissions, then deny contacts to apps that would prompt.

    Persisted app data is not erased.
    """
    for bundle_id in bundle_ids:
        subprocess.run(  # noqa: S603
            ["xcrun", "simctl", "terminate", udid, bundle_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        subprocess.run(  # noqa: S603
            ["xcrun", "simctl", "privacy", udid, "reset", "all", bundle_id],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    # After the resets, which would otherwise clear Calendar's contacts denial.
    for bundle_id in CONTACTS_DENIED_BUNDLE_IDS:
        subprocess.run(  # noqa: S603
            ["xcrun", "simctl", "privacy", udid, "revoke", "contacts", bundle_id],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )


APPEARANCES: tuple[str, ...] = ("light", "dark")
CONTENT_SIZES: tuple[str, ...] = (
    "extra-small",
    "small",
    "medium",
    "large",
    "extra-large",
    "extra-extra-large",
    "extra-extra-extra-large",
    "accessibility-medium",
    "accessibility-large",
    "accessibility-extra-large",
    "accessibility-extra-extra-large",
    "accessibility-extra-extra-extra-large",
)


def get_ui_setting(udid: str, setting: str) -> str:
    """Read a ``simctl ui`` setting such as ``appearance`` or ``content_size``."""
    return subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "ui", udid, setting],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()


def set_ui_setting(udid: str, setting: str, value: str) -> None:
    """Change a ``simctl ui`` setting; apps pick it up when they next draw."""
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "ui", udid, setting, value],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def add_media(udid: str, path: Path) -> None:
    """Import a photo or video into the simulator's Photos library."""
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "addmedia", udid, str(path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def reset_location_permission(udid: str, bundle_id: str) -> None:
    """Forget an app's location decision so its permission prompt appears again."""
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "privacy", udid, "reset", "location", bundle_id],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def set_simulator_location(udid: str, latitude: float, longitude: float) -> None:
    """Simulate a fixed device location until it is cleared."""
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "location", udid, "set", f"{latitude},{longitude}"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def clear_simulator_location(udid: str) -> None:
    """Stop simulating a device location."""
    subprocess.run(  # noqa: S603
        ["xcrun", "simctl", "location", udid, "clear"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def open_simulator_app(udid: str) -> None:
    """Open the selected Xcode's Device Hub focused on the target simulator."""
    developer_dir = os.environ.get("DEVELOPER_DIR")
    if not developer_dir:
        developer_dir = subprocess.run(
            ["xcode-select", "-p"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
    developer_path = Path(developer_dir)
    if developer_path.suffix == ".app":
        developer_path = developer_path / "Contents" / "Developer"
    device_hub = developer_path.parent / "Applications" / "DeviceHub.app"
    if not device_hub.is_dir():
        raise RuntimeError(
            f"Device Hub not found at {device_hub}. Select Xcode 27 or newer, "
            "or use --headless-simulator to run without a window."
        )
    subprocess.run(  # noqa: S603
        ["open", "-a", str(device_hub), f"devices:///manage/select?id={quote(udid, safe='')}"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
