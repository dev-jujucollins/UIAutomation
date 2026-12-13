"""Calendar launch, onboarding and unsaved drafts."""

from collections.abc import Generator

import pytest

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.calendar import CalendarHomePage, CalendarOnboardingPage, NewEventPage
from uiautomation.utils.app_launcher import AppLauncher

from ..timing import launch_app, measure


@pytest.fixture(scope="function")
def calendar_home(
    request, driver, app_launcher: AppLauncher
) -> Generator[CalendarHomePage, None, None]:
    """
    Launch Calendar app and provide home page object.

    Handles first-time onboarding screens automatically by dismissing
    location permissions and any other intro screens.

    Yields:
        CalendarHomePage instance.
    """
    launch_app(request, app_launcher, SystemApps.CALENDAR)

    # The onboarding wait already checks the live toolbar or day navigation bar.
    with measure("readiness"):
        onboarding = CalendarOnboardingPage(driver)
        assert onboarding.dismiss_all_onboarding(timeout=CalendarOnboardingPage.LAUNCH_TIMEOUT), (
            "Failed to reach Calendar home after onboarding"
        )
    yield CalendarHomePage(driver)


@pytest.fixture
def calendar_draft(request: pytest.FixtureRequest, calendar_home: CalendarHomePage) -> NewEventPage:
    """Own one Calendar editor, registering discard before opening it."""
    editor = NewEventPage(calendar_home.driver)
    request.addfinalizer(editor.discard)
    return calendar_home.tap_add_event()
