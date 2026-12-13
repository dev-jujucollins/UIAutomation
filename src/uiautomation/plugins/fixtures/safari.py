"""Safari and its local fixture server."""

from collections.abc import Generator

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.safari import SafariPage
from uiautomation.utils.app_launcher import AppLauncher
from uiautomation.utils.local_site import serve_directory

from ..timing import launch_app, measure


@pytest.fixture(scope="session")
def fixture_site(request: pytest.FixtureRequest) -> Generator[str, None, None]:
    """Serve tests/integration/fixtures/site on 127.0.0.1 for Safari-based tests."""
    if request.config.getoption("--udid"):
        pytest.skip("A physical device cannot reach this Mac's localhost")
    with serve_directory(
        request.config.rootpath / "tests" / "integration" / "fixtures" / "site"
    ) as url:
        yield url


@pytest.fixture
def safari_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> SafariPage:
    """Relaunch Safari past its first-launch notices to a usable address bar."""
    launch_app(request, app_launcher, SystemApps.SAFARI)
    page = SafariPage(driver)
    with measure("readiness"):
        page.wait_until_ready()
    return page
