"""Prepare WebDriverAgent and simulator workers before test timers start."""

import fcntl
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from uiautomation.drivers.ios_driver import IOSDriverConfig
from uiautomation.utils.appium_service import is_local_appium_url
from uiautomation.utils.parallel import worker_slot
from uiautomation.utils.simulator_control import (
    boot_worker_simulator,
    get_preferred_simulator,
    reset_simulator_app_state,
)
from uiautomation.utils.wda_setup import (
    ensure_prebuilt_wda,
    has_prebuilt_wda,
    slot_wda_build,
)

from .state import RUN_REPORT, _starts_session


def pytest_collection_finish(session: pytest.Session) -> None:
    """Build WDA before fixtures start, outside per-test timeouts."""
    # fixturenames includes indirect fixtures, so this means "will start a session".
    if _uses_prebuilt_wda(session.config) and any(map(_starts_session, session.items)):
        _prepare_wda(session.config)
        _prepare_worker_simulator(session.config)


def _prepare_worker_simulator(config: pytest.Config) -> None:
    """Create and boot a parallel worker's simulator before any test timer starts.

    A new simulator's first boot takes about 40 s, which would otherwise count against
    the first test's timeout.
    """
    slot = worker_slot(config)
    if slot is None:
        return
    base = get_preferred_simulator(
        config.getoption("--device-name"), config.getoption("--platform-version")
    )
    # simctl calls from several workers at once can hang CoreSimulator for 30 s or more,
    # so workers take turns preparing; the session then skips its own reset.
    with _exclusive(_wda_derived_data().parent / ".simulator-prep.lock"):
        worker = boot_worker_simulator(base, slot.index)
        if _resets_simulator_state(config):
            reset_simulator_app_state(worker.udid)
    slot_wda_build(_wda_derived_data(), slot.index)


def pytest_sessionstart(session: pytest.Session) -> None:
    """Record the base target on a parallel run's controller, which starts no session."""
    config = session.config
    if not (
        config.getoption("numprocesses", default=0)
        and not hasattr(config, "workerinput")
        and _uses_prebuilt_wda(config)
    ):
        return
    try:
        base = get_preferred_simulator(
            config.getoption("--device-name"), config.getoption("--platform-version")
        )
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # Metadata only: workers report the real failure when they resolve their target.
        return
    config.stash[RUN_REPORT].set_target(base.name, base.platform_version)


def _uses_prebuilt_wda(config: pytest.Config) -> bool:
    """Simulator runs against a local Appium use a WDA build made before tests start."""
    return (
        bool(config.getoption("--run-integration"))
        and not config.getoption("--udid")
        and not config.option.collectonly
        and is_local_appium_url(config.getoption("--appium-server"))
    )


def _prepare_wda(config: pytest.Config) -> None:
    """Build WDA outside per-test timeouts; a first build takes minutes."""
    derived_data = _wda_derived_data()
    if has_prebuilt_wda(derived_data):
        return
    # Parallel workers collect at the same time: one builds, the rest wait and reuse it.
    with _exclusive(derived_data.parent / ".wda-build.lock"):
        if not has_prebuilt_wda(derived_data):
            _build_wda(config, derived_data)


@contextmanager
def _exclusive(lock_path: Path) -> Generator[None, None, None]:
    """Hold a lock shared by all pytest processes on this machine."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _resets_simulator_state(config: pytest.Config) -> bool:
    return not (config.getoption("--skip-simulator-state-reset") or config.getoption("--no-reset"))


def _wda_derived_data() -> Path:
    return Path(IOSDriverConfig().derived_data_path or "").resolve()


def _build_wda(config: pytest.Config, derived_data: Path) -> None:
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(
            "Building WebDriverAgent for simulators (first run or after an Xcode/Appium "
            "update; up to 10 minutes)..."
        )
    try:
        ensure_prebuilt_wda(derived_data)
    except subprocess.CalledProcessError as error:
        tail = "\n".join((error.stderr or error.stdout or "").splitlines()[-20:])
        raise pytest.UsageError(f"WebDriverAgent build failed:\n{tail}") from error
    except subprocess.TimeoutExpired as error:
        raise pytest.UsageError("WebDriverAgent build exceeded 10 minutes.") from error
