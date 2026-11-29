"""Calendar Home Page object for iOS Calendar app automation."""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

from selenium.common.exceptions import StaleElementReferenceException

from ..base_page import BasePage

if TYPE_CHECKING:
    from .calendars_list import CalendarsListPage
    from .new_event import NewEventPage


MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


class CalendarHomePage(BasePage):
    """
    Page object for the Calendar app home screen (Month view).

    Provides methods to interact with the calendar month view,
    navigate between dates, and access calendar features.
    """

    # Locators (Day View is the default)
    # Navigation bar elements
    MONTH_VIEW_NAV_BAR = (BasePage.By.ACCESSIBILITY_ID, "MonthViewContainerView")
    DAY_VIEW_NAV_BAR = (BasePage.By.ACCESSIBILITY_ID, "DayViewContainerView")
    BACK_BUTTON = (
        BasePage.By.IOS_CLASS_CHAIN,
        "**/XCUIElementTypeNavigationBar[`name == 'DayViewContainerView'`]/XCUIElementTypeButton[1]",
    )
    TOGGLE_VIEW_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "toggle-day-list-view")
    SEARCH_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "searchbar-button")
    ADD_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "add-plus-button")
    # iOS 27.2 and earlier label the selected day "Saturday – Nov 28, 2026"; 27.3 dropped it.
    CURRENT_DAY_LABEL = (BasePage.By.ACCESSIBILITY_ID, "current-day")
    # The day strip shows unselected days as buttons and the selected day as an Other named
    # "Today, Saturday, November 28" or "Saturday, November 21".
    SELECTED_DAY = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeOther' AND name MATCHES "
        "'^(Today, )?(Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday), "
        "[A-Za-z]+ [0-9]{1,2}$'",
    )
    # iOS 27.3 titles day view with the selected month and year, e.g. "November 2026".
    MONTH_TITLE = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeStaticText' AND name MATCHES '^[A-Za-z]+ [0-9]{4}$'",
    )

    # Toolbar buttons
    TODAY_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "today-button")
    CALENDARS_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "calendars-button")
    INBOX_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "inbox-button")
    TOOLBAR = (BasePage.By.ACCESSIBILITY_ID, "Toolbar")

    HEALTH_LOCATORS = (
        "DAY_VIEW_NAV_BAR",
        "TOOLBAR",
        "TODAY_BUTTON",
        "ADD_BUTTON",
        "CALENDARS_BUTTON",
        "INBOX_BUTTON",
        "SEARCH_BUTTON",
        "SELECTED_DAY",
        "TOGGLE_VIEW_BUTTON",
    )

    # Today's date element in the horizontal date picker (has "Today" in name)
    TODAY_DATE_ELEMENT = (
        BasePage.By.IOS_PREDICATE,
        "name CONTAINS 'Today' AND type == 'XCUIElementTypeOther'",
    )

    def is_on_calendar_home(self) -> bool:
        """
        Check if currently on Calendar home page.

        Returns:
            True if on Calendar home (day view).
        """
        # Day View is the default - check for toolbar or navigation bar
        return self.is_element_visible(self.TOOLBAR) or self.is_element_visible(
            self.DAY_VIEW_NAV_BAR
        )

    def is_on_month_view(self, timeout: int = BasePage.DEFAULT_TIMEOUT) -> bool:
        """Identify month view by its own navigation bar, not the shared toolbar."""
        return self.is_element_visible(self.MONTH_VIEW_NAV_BAR, timeout=timeout)

    def get_current_month(self) -> str | None:
        """
        Get the month of the selected day.

        Returns:
            Month name (e.g., "January") or None.
        """
        try:
            return MONTHS[self.get_selected_date().month - 1]
        except ValueError:
            return None

    def tap_today(self) -> None:
        """Navigate to today's date."""
        self.click(self.TODAY_BUTTON)
        expected = self.get_device_date()
        self._get_wait(None).until(
            lambda _: self.get_selected_date() == expected,
            "Calendar did not navigate to the target's current date",
        )

    def select_another_visible_day(self) -> date:
        """Select an unselected date in the day strip and verify navigation."""
        before = self.get_selected_date()
        locator = (
            self.By.IOS_PREDICATE,
            "type == 'XCUIElementTypeButton' AND name MATCHES "
            "'^(Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday), [A-Za-z]+ [0-9]+$'",
        )
        candidates = [element for element in self.find_elements(locator) if element.is_displayed()]
        if not candidates:
            raise AssertionError("No alternate date is visible in Calendar's day strip")
        candidates[0].click()
        self._get_wait(None).until(
            lambda _: self.get_selected_date() != before, "Calendar date did not change"
        )
        return self.get_selected_date()

    def tap_back_to_month(self) -> None:
        """
        Tap the Back button to navigate to Month view.

        The Back button is labeled with the current month name
        (e.g., "January") and is located in the top left corner.
        """
        self.click(self.BACK_BUTTON)

    def tap_add_event(self) -> NewEventPage:
        """
        Tap the Add button to create a new event.

        Returns:
            NewEventPage instance.
        """
        from .new_event import NewEventPage

        self.click(self.ADD_BUTTON)
        return NewEventPage(self.driver)

    def tap_calendars(self) -> CalendarsListPage:
        """
        Tap the Calendars button to view calendar list.

        Returns:
            CalendarsListPage instance.
        """
        from .calendars_list import CalendarsListPage

        self.click(self.CALENDARS_BUTTON)
        return CalendarsListPage(self.driver)

    def tap_search(self) -> None:
        """Tap the Search button."""
        self.click(self.SEARCH_BUTTON)

    def tap_toggle_view(self) -> None:
        """Tap the toggle view button to switch between single day and list view."""
        self.click(self.TOGGLE_VIEW_BUTTON)

    def tap_inbox(self) -> None:
        """Tap the Inbox button."""
        self.click(self.INBOX_BUTTON)

    def tap_date(self, date_name: str) -> None:
        """
        Tap a specific date in the calendar.

        Args:
            date_name: The date's accessibility name (e.g., "Monday, January 12").
        """
        date_locator = (BasePage.By.ACCESSIBILITY_ID, date_name)
        self.click(date_locator)

    def get_date_event_count(self, date_name: str) -> str | None:
        """
        Get the event count for a specific date.

        Args:
            date_name: The date's accessibility name.

        Returns:
            Event count string (e.g., "2 events", "No events") or None.
        """
        date_locator = (BasePage.By.ACCESSIBILITY_ID, date_name)
        if self.is_element_present(date_locator, timeout=3):
            element = self.find_element(date_locator)
            value = element.get_attribute("value")
            if isinstance(value, str):
                return value
        return None

    def get_visible_dates_with_events(self) -> list[str]:
        """
        Get list of visible dates that have events.

        Returns:
            List of date names that have events.
        """
        # Look for event buttons in day view (event-shown:* prefix)
        dates_with_events = []
        event_buttons = self.find_elements(
            (
                BasePage.By.IOS_PREDICATE,
                "type == 'XCUIElementTypeButton' AND name BEGINSWITH 'event-shown:'",
            )
        )

        for button in event_buttons:
            try:
                name = button.get_attribute("name")
                if name and isinstance(name, str):
                    dates_with_events.append(name)
            except StaleElementReferenceException:
                continue

        return dates_with_events

    def scroll_to_next_month(self) -> None:
        """Scroll down to view the next month."""
        self.scroll_down()

    def scroll_to_previous_month(self) -> None:
        """Scroll up to view the previous month."""
        self.scroll_up()

    def is_today_selected(self) -> bool:
        """Compare the selected day with the device's local date."""
        return self.get_selected_date() == self.get_device_date()

    def get_device_date(self) -> date:
        """Read Appium's target date; simulators use the server's clock/timezone."""
        value = self.driver.execute_script("mobile: getDeviceTime", {"format": "YYYY-MM-DD"})
        if not isinstance(value, str):
            raise ValueError(f"Unexpected device date: {value!r}")
        return date.fromisoformat(value)

    @staticmethod
    def parse_selected_date(label: str) -> date:
        """Parse the English current-day label, rejecting incomplete dates."""
        for number, month in enumerate(MONTHS, start=1):
            match = re.search(rf"\b(?:{month}|{month[:3]})\s+(\d{{1,2}}),?\s+(\d{{4}})\b", label)
            if match:
                return date(int(match[2]), number, int(match[1]))
        raise ValueError(f"Unrecognized Calendar date label: {label!r}")

    def get_selected_date(self) -> date:
        """Read the displayed day rather than presence of a Today control."""
        if not self.driver.find_elements(*self.CURRENT_DAY_LABEL):
            return self._get_day_strip_date()
        label = self.get_attribute(self.CURRENT_DAY_LABEL, "label")
        if label is None:
            raise ValueError("Calendar current-day control has no date label")
        return self.parse_selected_date(label)

    def _get_day_strip_date(self) -> date:
        """Combine the day strip's selected day with the month title's year (iOS 27.3+)."""
        days = self._visible_names(self.SELECTED_DAY)
        titles = self._visible_names(self.MONTH_TITLE)
        if not days:
            raise ValueError("Calendar shows no selected day")
        if not titles:
            raise ValueError("Calendar shows no month title")
        return self.parse_day_strip_date(days[0], titles[0])

    def _visible_names(self, locator: tuple[str, str]) -> list[str]:
        names = []
        for element in self.driver.find_elements(*locator):
            try:
                name = element.get_attribute("name")
                if isinstance(name, str) and element.is_displayed():
                    names.append(name)
            except StaleElementReferenceException:
                continue
        return names

    @classmethod
    def parse_day_strip_date(cls, day: str, title: str) -> date:
        """Parse "Today, Saturday, November 28" with the year from "November 2026"."""
        title_month, _, year_text = title.rpartition(" ")
        if title_month not in MONTHS or not year_text.isdigit():
            raise ValueError(f"Unrecognized Calendar month title: {title!r}")
        selected = cls.parse_selected_date(f"{day.removeprefix('Today, ')}, {year_text}")
        # A week that spans New Year can show a day from the month next to the title's.
        offset = selected.month - (MONTHS.index(title_month) + 1)
        if offset == 11:
            return selected.replace(year=selected.year - 1)
        if offset == -11:
            return selected.replace(year=selected.year + 1)
        return selected
