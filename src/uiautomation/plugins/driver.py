"""Driver lifetime, display restoration and shared device fixtures."""

import logging
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.drivers.ios_driver import IOSDriver, IOSDriverConfig
from uiautomation.utils.app_launcher import AppLauncher
from uiautomation.utils.appium_service import is_local_appium_url
from uiautomation.utils.parallel import worker_slot
from uiautomation.utils.simulator_control import (
    ensure_worker_simulator,
    get_preferred_simulator,
    get_ui_setting,
    set_ui_setting,
    stop_stray_wda,
)
from uiautomation.utils.ui_snapshots import save_snapshot
from uiautomation.utils.wda_setup import (
    slot_wda_path,
)

from .simulator import _uses_prebuilt_wda, _wda_derived_data
from .state import DISPLAY_SETTINGS, RUN_DIRECTORY, SESSION_STARTING
from .timing import measure


@pytest.fixture(scope="session")
def driver_config(request) -> IOSDriverConfig:
    """
    Create driver configuration from command line options.

    Returns:
        IOSDriverConfig instance.
    """
    udid = request.config.getoption("--udid")
    team_id = request.config.getoption("--team-id")
    device_name = request.config.getoption("--device-name")
    platform_version = request.config.getoption("--platform-version")

    slot = worker_slot(request.config)
    appium_server_url = request.config.getoption("--appium-server")
    if udid is None:
        preferred_simulator = get_preferred_simulator(device_name, platform_version)
        if slot is not None:
            # Each parallel worker gets its own simulator of the same model and runtime.
            preferred_simulator = ensure_worker_simulator(preferred_simulator, slot.index)
            appium_server_url = slot.appium_url
        device_name = preferred_simulator.name
        platform_version = preferred_simulator.platform_version

    config = IOSDriverConfig(
        device_name=device_name,
        platform_version=platform_version,
        appium_server_url=appium_server_url,
        wda_local_port=slot.wda_port if slot else None,
        derived_data_path=str(
            slot_wda_path(_wda_derived_data(), slot.index) if slot else _wda_derived_data()
        ),
        mjpeg_server_port=slot.mjpeg_port if slot else None,
        no_reset=request.config.getoption("--no-reset"),
        # Parallel workers were reset during collection (see _prepare_worker_simulator).
        reset_simulator_state=slot is None
        and not request.config.getoption("--skip-simulator-state-reset"),
        restart_simulator=request.config.getoption("--restart-simulator"),
        open_simulator_app=not request.config.getoption("--headless-simulator"),
        appium_log_path=str(request.config.stash[RUN_DIRECTORY] / "appium.log"),
        prebuild_wda_for_simulator=_uses_prebuilt_wda(request.config),
        udid=udid,
        xcode_org_id=team_id,
    )

    # Warn if physical device without team ID
    if udid and not team_id:
        print("\n⚠️  WARNING: Physical device UDID provided without --team-id.")
        print("   WebDriverAgent signing may fail. Get your Team ID from:")
        print("   Xcode > Preferences > Accounts > Your Apple ID > Team ID\n")

    return config


@pytest.fixture(scope="session")
def ios_driver(
    request: pytest.FixtureRequest, driver_config: IOSDriverConfig
) -> Generator[IOSDriver, None, None]:
    """
    Create and manage iOS driver session for entire test session.

    Yields:
        IOSDriver instance.
    """
    # Only the first test to request the session gets the start-up budget.
    request.config.stash[SESSION_STARTING] = True
    driver = IOSDriver(config=driver_config)
    originals: dict[str, str] = {}
    try:
        with measure("start session"):
            driver.start()
        if driver_config.udid and not request.config.getoption("--udid"):
            for setting, option in DISPLAY_SETTINGS.items():
                value = request.config.getoption(option)
                if value is not None:
                    originals[setting] = get_ui_setting(driver_config.udid, setting)
                    set_ui_setting(driver_config.udid, setting, value)
        yield driver
    finally:
        # Put the simulator's own display settings back, even after a failed run.
        for setting, value in originals.items():
            try:
                set_ui_setting(str(driver_config.udid), setting, value)
            except (OSError, subprocess.SubprocessError):
                logging.getLogger(__name__).exception("Unable to restore %s", setting)
        driver.quit()
        # Appium leaves WDA's xcodebuild running after the session. It holds the simulator,
        # which makes the next run's simctl calls hang, and port 8100, which a serial run on
        # another simulator needs. Simulators stay booted, so only WDA is stopped.
        if (
            driver_config.udid
            and request.config.getoption("--udid") is None
            and is_local_appium_url(request.config.getoption("--appium-server"))
        ):
            try:
                stop_stray_wda(driver_config.udid)
            except (OSError, subprocess.SubprocessError):
                logging.getLogger(__name__).exception("Unable to stop WebDriverAgent")


@pytest.fixture(scope="function")
def driver(ios_driver: IOSDriver):
    """
    Provide the underlying WebDriver for individual tests.

    App-specific fixtures establish state; this fixture reuses the session.

    Returns:
        Appium WebDriver instance.
    """
    return ios_driver.driver


@pytest.fixture(scope="session")
def is_simulator(request) -> bool:
    """
    Return whether current test target is an iOS simulator.

    Returns:
        True for simulator runs, False for physical devices.
    """
    return request.config.getoption("--udid") is None


@pytest.fixture
def ui_snapshot(request: pytest.FixtureRequest, driver: WebDriver):
    """Save a normalized snapshot of the current screen beside this run's ``run.json``.

    Call it last in a test: on iOS 27 a full page source can disturb later visibility
    checks in the same app launch.
    """

    def save(screen: str) -> Path:
        return save_snapshot(request.config.stash[RUN_DIRECTORY], screen, driver.page_source)

    return save


@pytest.fixture(scope="function")
def app_launcher(driver) -> AppLauncher:
    """
    Provide app launcher utility.

    Returns:
        AppLauncher instance.
    """
    return AppLauncher(driver)


@pytest.fixture
def lifecycle_simulator(request: pytest.FixtureRequest, is_simulator: bool) -> None:
    """Require an explicit simulator selection before accessing writable app data."""
    if not request.config.getoption("--run-lifecycle"):
        pytest.skip("Owned-data tests require --run-lifecycle")
    if not is_simulator:
        pytest.skip("Owned-data lifecycle tests require a simulator")
    if request.config.getoption("--device-name") is None:
        raise pytest.UsageError("Lifecycle tests require --device-name for an isolated simulator")
