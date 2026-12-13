"""Files, Photos and Reminders app fixtures."""

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.files import FilesPage
from uiautomation.pages.photos import PhotosLibraryPage
from uiautomation.pages.reminders import NewReminderPage, RemindersHomePage
from uiautomation.utils.app_launcher import AppLauncher

from ..timing import launch_app, measure


@pytest.fixture
def files_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> FilesPage:
    """Relaunch Files to its document browser."""
    launch_app(request, app_launcher, SystemApps.FILES)
    page = FilesPage(driver)
    with measure("readiness"):
        page.wait_until_ready()
    return page


@pytest.fixture
def photos_library(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> PhotosLibraryPage:
    """Relaunch Photos past What's New and permission prompts to the Library grid."""
    launch_app(request, app_launcher, SystemApps.PHOTOS)
    library = PhotosLibraryPage(driver)
    with measure("readiness"):
        library.wait_until_ready()
    return library


@pytest.fixture
def reminders_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> RemindersHomePage:
    """Relaunch Reminders past first-launch screens to its lists overview."""
    launch_app(request, app_launcher, SystemApps.REMINDERS)
    home = RemindersHomePage(driver)
    with measure("readiness"):
        home.wait_until_ready()
    return home


@pytest.fixture
def reminder_draft(
    request: pytest.FixtureRequest, reminders_home: RemindersHomePage
) -> NewReminderPage:
    """Register the discard before opening a test-owned, unsaved New Reminder sheet."""
    request.addfinalizer(NewReminderPage(reminders_home.driver).discard)
    return reminders_home.open_new_reminder()
