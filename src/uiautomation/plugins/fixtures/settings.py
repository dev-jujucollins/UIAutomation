"""Settings and Wi-Fi restoration."""

from collections.abc import Generator

import pytest

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.settings import SettingsHomePage, WifiSettingsPage
from uiautomation.utils.app_launcher import AppLauncher

from ..timing import launch_app, measure


@pytest.fixture(scope="function")
def settings_app(
    request, driver, app_launcher: AppLauncher
) -> Generator[SettingsHomePage, None, None]:
    """
    Launch Settings app and provide home page object.

    Yields:
        SettingsHomePage instance.
    """
    launch_app(request, app_launcher, SystemApps.SETTINGS)
    settings_home = SettingsHomePage(driver)

    # Wait for Settings to be visually ready.
    with measure("readiness"):
        settings_home.assert_home_visually_ready()

    yield settings_home


@pytest.fixture
def restored_wifi(request, settings_app: SettingsHomePage, is_simulator: bool) -> WifiSettingsPage:
    """Restore radio state even when a test or enabling Wi-Fi fails."""
    if is_simulator:
        pytest.skip("Wi-Fi radio controls require physical hardware")
    page = settings_app.go_to_wifi()
    initial_state = page.is_wifi_enabled()

    def restore() -> None:
        if initial_state:
            page.enable_wifi()
        else:
            page.disable_wifi()

    request.addfinalizer(restore)
    return page
