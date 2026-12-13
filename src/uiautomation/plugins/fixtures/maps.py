"""Maps permissions, location, navigation and idle settings."""

from collections.abc import Generator

import pytest
from appium.webdriver.webdriver import WebDriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.maps import MapsPage
from uiautomation.pages.system_prompts import answer_system_prompt
from uiautomation.utils.app_launcher import AppLauncher
from uiautomation.utils.simulator_control import (
    clear_simulator_location,
    reset_location_permission,
    set_simulator_location,
)

from ..timing import measure

APPLE_PARK_COORDINATES = (37.3349, -122.00902)
# Seconds WebDriverAgent waits for an app to go idle before each action (XCUITest setting).
DEFAULT_IDLE_TIMEOUT = 10.0
# Zero makes WebDriverAgent skip idle checks entirely; see the maps_home fixture.
MAPS_IDLE_TIMEOUT = 0.0


@pytest.fixture
def maps_home(
    request: pytest.FixtureRequest, is_simulator: bool
) -> Generator[MapsPage, None, None]:
    """Use Apple Park for each Maps test and restore simulator state afterward."""
    if not is_simulator:
        pytest.skip("Maps coverage requires a simulator")
    driver: WebDriver = request.getfixturevalue("driver")
    launcher: AppLauncher = request.getfixturevalue("app_launcher")
    udid = driver.capabilities["udid"]
    page: MapsPage | None = None

    def reset_permission() -> None:
        reset_location_permission(udid, SystemApps.MAPS.value)
        if page is not None:
            # Maps has terminated. Only SpringBoard alerts may still need a response.
            try:
                WebDriverWait(driver, 3, poll_frequency=0.2).until(
                    lambda _: answer_system_prompt(driver, "Maps", "deny")
                )
            except TimeoutException:
                pass

    # Maps can keep animating, and XCTest then waits for it to go idle around every tap.
    # A short timeout is not enough: WebDriverAgent bounds the event-loop wait with it, but
    # the animation wait that follows can still run 20-35 s, which pushed cold first runs
    # past the test timeout. Zero skips the checks entirely, as the Swift suite does for
    # Maps; Maps page objects wait for explicit state. Registered first so it is restored
    # last, after the cleanup taps below.
    previous_idle = driver.get_settings().get("waitForIdleTimeout", DEFAULT_IDLE_TIMEOUT)
    request.addfinalizer(lambda: driver.update_settings({"waitForIdleTimeout": previous_idle}))
    driver.update_settings({"waitForIdleTimeout": MAPS_IDLE_TIMEOUT})

    def stop() -> None:
        with measure("terminate"):
            launcher.terminate(SystemApps.MAPS)

    request.addfinalizer(lambda: clear_simulator_location(udid))
    request.addfinalizer(reset_permission)
    request.addfinalizer(stop)
    stop()
    with measure("reset permission"):
        reset_permission()
    with measure("set location"):
        set_simulator_location(udid, *APPLE_PARK_COORDINATES)
    with measure("launch"):
        launcher.launch(SystemApps.MAPS)
    page = MapsPage(driver)
    permission = getattr(request, "param", "deny")
    if permission not in ("allow", "deny"):
        raise ValueError("Maps permission must be allow or deny")
    with measure("readiness"):
        page.wait_until_ready(permission)
    request.addfinalizer(page.close_to_home)
    yield page


@pytest.fixture
def maps_navigation_guard(request: pytest.FixtureRequest, is_simulator: bool) -> None:
    """Require explicit opt-in and simulator selection before starting guidance."""
    if not request.config.getoption("--run-maps-navigation"):
        pytest.skip("Maps navigation test requires --run-maps-navigation")
    if not is_simulator:
        pytest.skip("Maps navigation test requires a simulator")
    if request.config.getoption("--device-name") is None:
        raise pytest.UsageError("Maps navigation test requires --device-name")


@pytest.fixture
def apple_park_maps(
    request: pytest.FixtureRequest, maps_navigation_guard: None, maps_home: MapsPage
) -> MapsPage:
    """Recenter at the shared Apple Park location and own navigation cleanup."""
    request.addfinalizer(maps_home.end_navigation)
    maps_home.recenter_at_apple_park()
    return maps_home
