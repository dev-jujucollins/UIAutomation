"""Keep macOS simulator housekeeping from failing test runs.

After a macOS update, the first use of a simulator makes macOS re-mount its simulator
runtimes. While it does, CoreSimulator shuts down booted simulators ("a path is on an
unmounting volume") and briefly reports runtimes as unavailable, so a run started then
fails part-way through for reasons unrelated to the apps. ``wait_for_simulators`` holds
a run until that settles; ``simulator_problem`` recognizes the failures it causes.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable, Iterable

from .simulator_control import _runtime_version

# Seconds without re-mount activity before a run starts.
QUIET_SECONDS = 60
# A just-started simulator service has not begun re-mounting yet, so wait this long first.
STARTUP_SECONDS = 30
POLL_SECONDS = 10
DEFAULT_TIMEOUT = 600
# Seconds to wait at most; 0 skips the wait.
TIMEOUT_VARIABLE = "UIAUTOMATION_SIMULATOR_WAIT"

_REMOUNT_LOG = (
    'process == "simdiskimaged" AND '
    '(eventMessage CONTAINS[c] "mount" OR eventMessage CONTAINS[c] "retry")'
)

# Failure text from CoreSimulator, xcodebuild and Appium when the Mac's simulator
# service fails underneath a run.
_PROBLEM_PHRASES = (
    "unmounting volume",
    "simulator runtime is not available",
    "runtime path not found",
    "(ipc/mig) server died",
    "invalid device state",
    "coresimulatorservice connection became invalid",
    "coresimulator is out of date",
)


def simulator_problem(texts: Iterable[str]) -> str | None:
    """Explain a failure caused by the Mac's simulator service rather than the tests."""
    for text in texts:
        lowered = text.lower()
        for phrase in _PROBLEM_PHRASES:
            if phrase in lowered:
                return (
                    f"The Mac's simulator service failed during the run ({phrase}), "
                    "not the tests. This usually follows a macOS or Xcode update: run "
                    "`uiautomation wait-for-simulators`, then rerun."
                )
    return None


def _run(command: list[str], timeout: float = 60) -> str:
    return subprocess.run(  # noqa: S603
        command, check=True, capture_output=True, text=True, timeout=timeout
    ).stdout


def available_ios_versions() -> set[str]:
    """iOS versions with a usable runtime; asking also starts the simulator service."""
    payload = json.loads(_run(["xcrun", "simctl", "list", "runtimes", "-j"]))
    return {
        version
        for runtime in payload.get("runtimes", [])
        if runtime.get("isAvailable")
        and (version := _runtime_version(runtime.get("identifier", "")))
    }


def installed_ios_versions() -> set[str] | None:
    """iOS versions with a runtime image on disk, usable or not; None if unknown."""
    try:
        payload = json.loads(_run(["xcrun", "simctl", "runtime", "list", "-j"]))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return {
        str(image.get("version"))
        for image in payload.values()
        if str(image.get("platformIdentifier", "")).endswith("iphonesimulator")
    }


def unusable_runtimes() -> list[str]:
    """Runtime images macOS can't use, which it retries mounting after each update."""
    payload = json.loads(_run(["xcrun", "simctl", "runtime", "list", "-j"]))
    return [
        f"{image.get('version')} ({image.get('build')}): "
        f"{image.get('unusableErrorMessage') or 'unusable'} [{identifier}]"
        for identifier, image in sorted(payload.items())
        if image.get("state") == "Unusable"
    ]


def simulator_version(udid: str) -> str | None:
    """The iOS version of a simulator, available or not."""
    payload = json.loads(_run(["xcrun", "simctl", "list", "devices", "-j"]))
    for runtime, devices in payload.get("devices", {}).items():
        if any(device.get("udid") == udid for device in devices):
            return _runtime_version(runtime)
    return None


def parse_elapsed(value: str) -> int:
    """Seconds from ps's ``[[dd-]hh:]mm:ss`` elapsed time."""
    days, _, clock = value.strip().rpartition("-")
    seconds = 0
    for part in clock.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds + int(days or 0) * 86400


def service_uptime() -> int | None:
    """Seconds since CoreSimulatorService started, or None if it isn't running."""
    try:
        listing = _run(["ps", "-axo", "etime=,comm="], timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in listing.splitlines():
        elapsed, _, command = line.strip().partition(" ")
        if command.strip().endswith("CoreSimulatorService"):
            return parse_elapsed(elapsed)
    return None


def remounting(seconds: int = QUIET_SECONDS) -> bool:
    """Whether macOS mounted, unmounted or retried a runtime image in the last ``seconds``."""
    try:
        log = _run(
            [
                "log",
                "show",
                "--style",
                "compact",
                "--last",
                f"{seconds}s",
                "--predicate",
                _REMOUNT_LOG,
            ]
        )
    except (OSError, subprocess.SubprocessError):
        # An unreadable log must not block runs; the other checks still apply.
        return False
    return any(line.strip() and not line.startswith("Timestamp") for line in log.splitlines())


def configured_timeout() -> float:
    """Maximum wait from ``UIAUTOMATION_SIMULATOR_WAIT``, else the default."""
    value = os.environ.get(TIMEOUT_VARIABLE, "").strip()
    try:
        return max(float(value), 0.0) if value else DEFAULT_TIMEOUT
    except ValueError:
        return DEFAULT_TIMEOUT


def not_ready_reason(platform_version: str | None) -> str | None:
    """Why a run should not start yet, or None when simulators are settled."""
    try:
        versions = available_ios_versions()
    except (OSError, ValueError, subprocess.SubprocessError):
        # No simctl (not a Mac) or it failed outright: the run reports that itself.
        return None
    if platform_version and platform_version not in versions:
        return f"the iOS {platform_version} runtime is not available"
    if not versions:
        return "no iOS runtime is available"
    uptime = service_uptime()
    if uptime is not None and uptime < STARTUP_SECONDS:
        return "the simulator service just started"
    if remounting():
        return "macOS is re-mounting simulator runtimes"
    return None


def wait_for_simulators(
    platform_version: str | None = None,
    *,
    timeout: float | None = None,
    log: Callable[[str], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> float:
    """Wait until the runtime is usable and macOS has stopped re-mounting runtimes.

    Returns the seconds waited. Raises RuntimeError if the runtime isn't installed, or
    if simulators are still not ready after ``timeout`` (default: ``configured_timeout``).
    """
    timeout = configured_timeout() if timeout is None else timeout
    log = log or (lambda message: print(message, flush=True))
    if timeout <= 0:
        return 0.0
    installed = installed_ios_versions()
    if platform_version and installed is not None and platform_version not in installed:
        raise RuntimeError(
            f"iOS {platform_version} simulator runtime is not installed "
            f"(installed: {', '.join(sorted(installed)) or 'none'}). "
            "Download it in Xcode > Settings > Components."
        )
    started = clock()
    announced = False
    while (reason := not_ready_reason(platform_version)) is not None:
        waited = clock() - started
        if waited >= timeout:
            raise RuntimeError(
                f"Simulators still not ready after {waited:.0f}s: {reason}. If this follows "
                "a macOS or Xcode update, wait a few minutes and retry, or restart the Mac."
            )
        if not announced:
            log(
                f"Waiting for simulators: {reason}. "
                "This happens after a restart or macOS update and can take a few minutes."
            )
            announced = True
        sleep(POLL_SECONDS)
    waited = clock() - started
    if announced:
        log(f"Simulators ready after {waited:.0f}s.")
    return waited
