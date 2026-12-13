"""Load the UIAutomation plugins and validate targets before accessing devices."""

from pathlib import Path
from uuid import uuid4

import pytest

from uiautomation.plugins.state import DISPLAY_SETTINGS, RUN_DIRECTORY, RUN_REPORT
from uiautomation.utils import terminal_output
from uiautomation.utils.appium_service import is_local_appium_url
from uiautomation.utils.parallel import reserve_simulators
from uiautomation.utils.run_reporting import RunReport
from uiautomation.utils.simulator_health import wait_for_simulators

pytest_plugins = (
    "uiautomation.plugins.collection",
    "uiautomation.plugins.simulator",
    "uiautomation.plugins.driver",
    "uiautomation.plugins.reporting",
    "uiautomation.plugins.fixtures.settings",
    "uiautomation.plugins.fixtures.calendar",
    "uiautomation.plugins.fixtures.maps",
    "uiautomation.plugins.fixtures.messages",
    "uiautomation.plugins.fixtures.library",
    "uiautomation.plugins.fixtures.safari",
)

# Opt-in suites that own data or guidance on one explicitly named simulator.
SERIAL_ONLY_FLAGS = ("--run-lifecycle", "--run-maps-navigation")


def pytest_configure(config: pytest.Config) -> None:
    """Assign a unique artifact location; simulator runs first wait for runtimes to settle."""
    if config.getoption("--udid") and any(map(config.getoption, DISPLAY_SETTINGS.values())):
        raise pytest.UsageError("--appearance and --content-size need a simulator, not --udid")
    if config.getoption("--run-integration") and config.getoption("numprocesses", default=0):
        if config.getoption("--udid"):
            raise pytest.UsageError("Physical devices run serially: use -n 0 with --udid.")
        if not is_local_appium_url(config.getoption("--appium-server")):
            raise pytest.UsageError(
                "Parallel simulator runs start a local Appium per worker; "
                "choose local Appium or run a physical --udid with -n 0."
            )
        # These suites only run when opted in, so rejecting the flags covers them before
        # any worker starts (a worker-side error would crash xdist instead).
        # "load" hands each worker a contiguous chunk up front, so one worker can own every
        # slow device test while another finishes its unit tests and idles. Workstealing
        # lets idle workers take queued tests. xdist reads this later (its configure is
        # trylast); other explicit --dist modes are kept.
        if config.getoption("dist", default=None) == "load":
            config.option.dist = "worksteal"
        serial_only = [flag for flag in SERIAL_ONLY_FLAGS if config.getoption(flag)]
        if serial_only:
            raise pytest.UsageError(
                f"{', '.join(serial_only)} tests use one named simulator and run serially: "
                "use -n 0."
            )
    if (
        config.getoption("--run-integration")
        and not config.getoption("--udid")
        and not is_local_appium_url(config.getoption("--appium-server"))
    ):
        raise pytest.UsageError(
            "Remote Appium requires --udid for a physical device. Simulator runs need local Appium."
        )
    config.stash[RUN_DIRECTORY] = Path(config.getoption("--artifacts-dir")).resolve() / uuid4().hex
    recorder = RunReport(
        config.stash[RUN_DIRECTORY],
        config.rootpath,
        config.getoption("--run-integration"),
        {
            "kind": "physical" if config.getoption("--udid") else "simulator",
            "device_name": config.getoption("--device-name"),
            "platform_version": config.getoption("--platform-version"),
        },
    )
    config.stash[RUN_REPORT] = recorder
    config.pluginmanager.register(recorder, "uiautomation-run-report")
    terminal_output.register(config)
    _wait_for_simulators(config)


def _wait_for_simulators(config: pytest.Config) -> None:
    """Hold a simulator run while macOS re-mounts runtimes, as it does after an update.

    Runs once, before xdist starts workers, so the wait is shared and a failure is a
    clean usage error rather than a worker crash.
    """
    if (
        not config.getoption("--run-integration")
        or config.getoption("--udid")
        or config.option.collectonly
        or hasattr(config, "workerinput")
    ):
        return
    reserve_simulators(config)
    try:
        wait_for_simulators(config.getoption("--platform-version"))
    except RuntimeError as error:
        raise pytest.UsageError(str(error)) from error
