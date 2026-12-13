"""Messages launch and unsent drafts."""

from collections.abc import Generator

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.messages import ComposeMessagePage, MessagesHomePage
from uiautomation.utils.app_launcher import AppLauncher

from ..timing import launch_app, measure


@pytest.fixture
def messages_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> Generator[MessagesHomePage, None, None]:
    """Launch Messages and return to its list without changing existing drafts."""
    launch_app(request, app_launcher, SystemApps.MESSAGES)
    with measure("readiness"):
        home = MessagesHomePage(driver).after_launch()
    yield home


@pytest.fixture
def message_draft(
    request: pytest.FixtureRequest, messages_home: MessagesHomePage
) -> ComposeMessagePage:
    """Register cleanup before opening a test-owned, unsent compose sheet."""
    page = ComposeMessagePage(messages_home.driver)
    request.addfinalizer(page.discard)
    return messages_home.open_compose()
