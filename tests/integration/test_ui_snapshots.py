"""Save the UI of each app's main screens so two iOS runtimes can be compared.

Run with `uiautomation snapshots`, on each runtime, then `uiautomation compare`.
Each test does as little as possible before its snapshot, so a step that breaks on a new
runtime does not lose the screen that changed, and ends with it: a full page source can
disturb later visibility checks in the same launch.
"""

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.calendar.calendar_home import CalendarHomePage
from uiautomation.pages.calendar.new_event import NewEventPage
from uiautomation.pages.contacts import ContactsPage
from uiautomation.pages.files import FilesPage
from uiautomation.pages.maps import MapsPage
from uiautomation.pages.messages.compose_message import ComposeMessagePage
from uiautomation.pages.messages.messages_home import MessagesHomePage
from uiautomation.pages.photos import PhotosLibraryPage
from uiautomation.pages.reminders import RemindersHomePage
from uiautomation.pages.safari import SafariPage
from uiautomation.pages.settings import SettingsHomePage

pytestmark = [pytest.mark.diagnostic, pytest.mark.snapshots]

FIXTURE_HOME = SafariPage.text("UIAutomation fixture page")


@pytest.mark.settings
def test_settings_home_snapshot(settings_app: SettingsHomePage, ui_snapshot) -> None:
    ui_snapshot("settings-home")


@pytest.mark.calendar
def test_calendar_home_snapshot(calendar_home: CalendarHomePage, ui_snapshot) -> None:
    # No navigation first: a step that breaks on a new runtime would lose the snapshot
    # of the very screen that changed. Dates are normalized, so any day compares.
    ui_snapshot("calendar-home")


@pytest.mark.calendar
def test_calendar_editor_snapshot(calendar_draft: NewEventPage, ui_snapshot) -> None:
    ui_snapshot("calendar-editor")


@pytest.mark.messages
def test_messages_home_snapshot(messages_home: MessagesHomePage, ui_snapshot) -> None:
    ui_snapshot("messages-home")


@pytest.mark.messages
def test_messages_compose_snapshot(message_draft: ComposeMessagePage, ui_snapshot) -> None:
    ui_snapshot("messages-compose")


@pytest.mark.contacts
def test_contacts_list_snapshot(
    request: pytest.FixtureRequest, driver: WebDriver, ui_snapshot
) -> None:
    page = ContactsPage(driver)
    request.addfinalizer(lambda: page.launcher.terminate(SystemApps.CONTACTS))
    page.relaunch()
    page.wait_until_ready()
    ui_snapshot("contacts-list")


@pytest.mark.maps
def test_maps_home_snapshot(maps_home: MapsPage, ui_snapshot) -> None:
    ui_snapshot("maps-home")


@pytest.mark.reminders
def test_reminders_overview_snapshot(reminders_home: RemindersHomePage, ui_snapshot) -> None:
    ui_snapshot("reminders-overview")


@pytest.mark.safari
def test_safari_snapshot(safari_home: SafariPage, fixture_site: str, ui_snapshot) -> None:
    # Safari reopens its last tab; load a known page so only Safari's own UI differs.
    safari_home.open_url(fixture_site, FIXTURE_HOME)
    ui_snapshot("safari-page")


@pytest.mark.photos
def test_photos_library_snapshot(photos_library: PhotosLibraryPage, ui_snapshot) -> None:
    ui_snapshot("photos-library")


@pytest.mark.files
def test_files_browser_snapshot(files_home: FilesPage, ui_snapshot) -> None:
    ui_snapshot("files-browser")
