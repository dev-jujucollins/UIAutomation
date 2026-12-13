"""
Settings App - Home Page Object
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from appium.webdriver.webdriver import WebDriver
from appium.webdriver.webelement import WebElement
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.support.wait import WebDriverWait

from ..base_page import BasePage

if TYPE_CHECKING:
    from .display_settings import DisplaySettingsPage
    from .general_settings import GeneralSettingsPage
    from .wifi_settings import WifiSettingsPage


class SettingsHomePage(BasePage):
    """
    Page object for the main Settings app home screen.

    Provides methods to navigate to various settings sections.
    """

    # Locators use the name attribute with com.apple.settings.* identifiers
    # Search field is an XCUIElementTypeSearchField in the bottom toolbar
    SEARCH_FIELD = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeSearchField' AND name == 'Search'",
    )

    # Main sections, matched by name attribute
    APPLE_ID_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.primaryAppleAccount'",
    )
    AIRPLANE_MODE = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.airplaneMode'",
    )
    WIFI_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.wifi'",
    )
    BLUETOOTH_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.bluetooth'",
    )
    CELLULAR_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.cellular'",
    )
    PERSONAL_HOTSPOT_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.personalHotspot'",
    )

    NOTIFICATIONS_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.notifications'",
    )
    SOUNDS_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.sounds'",
    )
    FOCUS_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.focus'",
    )
    SCREEN_TIME_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.screenTime'",
    )

    GENERAL_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.general'",
    )
    CONTROL_CENTER_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.controlCenter'",
    )
    DISPLAY_BRIGHTNESS_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.displayAndBrightness'",
    )
    HOME_SCREEN_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.homeScreen'",
    )
    ACCESSIBILITY_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.accessibility'",
    )
    WALLPAPER_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.wallpaper'",
    )

    SIRI_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.siri'",
    )
    FACE_ID_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.faceID'",
    )
    EMERGENCY_SOS_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.emergencySOS'",
    )

    BATTERY_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.battery'",
    )
    PRIVACY_CELL = (
        BasePage.By.IOS_PREDICATE,
        "name == 'com.apple.settings.privacy'",
    )

    # Collection view for scrolling (Settings uses a CollectionView, not a Table)
    # Simulator-safe rows near the top of the list; lower rows (e.g. Privacy) are not in the
    # accessibility tree until scrolled, and the 27.2 simulator shows "Appearance" instead
    # of Display & Brightness.
    HEALTH_LOCATORS = ("SETTINGS_APP", "GENERAL_CELL", "ACCESSIBILITY_CELL", "SEARCH_FIELD")
    SETTINGS_COLLECTION = (BasePage.By.IOS_CLASS_CHAIN, "**/XCUIElementTypeCollectionView[1]")
    SETTINGS_APP = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeApplication' AND (name == 'Settings' OR label == 'Settings')",
    )
    # Rows at the top of Settings. At the largest Dynamic Type sizes the Apple Account row
    # alone fills the screen, so one visible anchor is enough.
    INITIAL_SCREEN_ANCHOR_NAMES = {
        "com.apple.settings.primaryAppleAccount",
        "com.apple.settings.airplaneMode",
        "com.apple.settings.wifi",
        "com.apple.settings.bluetooth",
        "com.apple.settings.general",
        "com.apple.settings.accessibility",
    }

    def __init__(self, driver: WebDriver):
        """Initialize Settings home page."""
        super().__init__(driver)

    def is_on_settings_home(self) -> bool:
        """
        Check if currently on Settings home page.

        Returns:
            True if on Settings home.
        """
        return self.is_element_visible(self.GENERAL_CELL) or self.is_element_visible(self.WIFI_CELL)

    def get_home_readiness_failures(self) -> list[str]:
        """
        Return visual readiness failures for the Settings initial screen.

        Returns:
            List of readiness failure messages. Empty means ready.
        """
        # Full XML snapshots on iOS 27 can poison subsequent visibility results.
        # Query live elements so readiness checks do not change navigation behavior.
        try:
            applications = [
                element
                for element in self.driver.find_elements(*self.SETTINGS_APP)
                if element.is_displayed()
            ]
            if not applications:
                return ["Settings application root is not visible"]
            app = applications[0]
            if any(
                element.is_displayed()
                for element in app.find_elements(self.By.CLASS_NAME, "XCUIElementTypeAlert")
            ):
                return ["visible alert blocks Settings home"]
            # iOS 27.3 reports the sidebar collection view itself as not visible while its
            # rows are, so only the rows need to be visible.
            lists = [
                element
                for kind in ("XCUIElementTypeCollectionView", "XCUIElementTypeTable")
                for element in app.find_elements(self.By.CLASS_NAME, kind)
            ]
            if not lists:
                return ["Settings list is missing"]
            names = ", ".join(f"'{name}'" for name in sorted(self.INITIAL_SCREEN_ANCHOR_NAMES))
            anchors = {
                name
                for container in lists
                for element in container.find_elements(
                    self.By.IOS_PREDICATE, f"name IN {{{names}}}"
                )
                if element.is_displayed() and isinstance(name := element.get_attribute("name"), str)
            }
        except StaleElementReferenceException:
            return ["Settings hierarchy changed during readiness check"]
        if not anchors:
            return ["no expected initial Settings row is visible"]
        return []

    def is_home_visually_ready(self) -> bool:
        """Check live elements for a visible, unblocked Settings home."""
        return not self.get_home_readiness_failures()

    def assert_home_visually_ready(self) -> None:
        """Wait within one timeout budget for a usable Settings home."""
        failures: list[str] = []

        def ready(_driver: WebDriver) -> bool:
            nonlocal failures
            failures = self.get_home_readiness_failures()
            return not failures

        try:
            WebDriverWait(self.driver, self.DEFAULT_TIMEOUT).until(ready)
        except TimeoutException as error:
            raise AssertionError(
                "Settings app not visually ready: " + "; ".join(failures)
            ) from error

    # -------------------------------------------------------------------------
    # Search Functionality
    # -------------------------------------------------------------------------

    def search_settings(self, query: str) -> None:
        """
        Search within settings.

        Args:
            query: Search text.
        """
        # Search field is in the toolbar at the bottom of the screen
        # No need to scroll - just tap the search field directly
        # Wait for search field to be available
        self.wait_for_clickable(self.SEARCH_FIELD, timeout=5)
        self.click(self.SEARCH_FIELD)
        # Send keys to the search field
        self.send_keys(self.SEARCH_FIELD, query, clear_first=True)
        if query:
            self.wait_for_attribute(self.SEARCH_FIELD, "value", query)

    def clear_search(self) -> None:
        """Clear the search field."""
        cancel_button = (self.By.ACCESSIBILITY_ID, "Cancel")
        if self.is_element_present(cancel_button):
            self.click(cancel_button)

    # -------------------------------------------------------------------------
    # Navigation Methods - Network Section
    # -------------------------------------------------------------------------

    def go_to_wifi(self) -> WifiSettingsPage:
        """
        Navigate to Wi-Fi settings.

        Returns:
            WifiSettingsPage instance.
        """
        from .wifi_settings import WifiSettingsPage

        self.click(self.WIFI_CELL)
        return WifiSettingsPage(self.driver)

    def go_to_bluetooth(self) -> None:
        """Navigate to Bluetooth settings."""
        self.click(self.BLUETOOTH_CELL)

    def go_to_cellular(self) -> None:
        """Navigate to Cellular settings."""
        self.click(self.CELLULAR_CELL)

    def toggle_airplane_mode(self) -> None:
        """Toggle airplane mode switch."""
        self.set_airplane_mode(not self.is_airplane_mode_on())

    def set_airplane_mode(self, enabled: bool) -> None:
        """Set airplane mode and wait until its reported value matches.

        Args:
            enabled: Whether airplane mode should be on.
        """
        # The actual toggle is the inner XCUIElementTypeSwitch without a name
        # inside the parent element with name='com.apple.settings.airplaneMode'
        inner_switch = (
            self.By.IOS_CLASS_CHAIN,
            "**/XCUIElementTypeSwitch[`name == 'com.apple.settings.airplaneMode'`]"
            "/XCUIElementTypeSwitch",
        )
        # Try inner switch first, fall back to parent element
        click_locator = (
            inner_switch if self.is_element_present(inner_switch, timeout=2) else self.AIRPLANE_MODE
        )
        self.set_switch_state(self.AIRPLANE_MODE, enabled, click_locator=click_locator)

    def is_airplane_mode_on(self) -> bool:
        """
        Check if airplane mode is enabled.

        Returns:
            True if airplane mode is on.
        """
        # The parent switch element has the value
        element = self.find_element(self.AIRPLANE_MODE, timeout=5)
        value = element.get_attribute("value")
        if value not in ("0", "1"):
            raise ValueError(f"Invalid Airplane Mode switch value: {value!r}")
        return value == "1"

    # -------------------------------------------------------------------------
    # Navigation Methods - General Section
    # -------------------------------------------------------------------------

    def go_to_general(self) -> GeneralSettingsPage:
        """
        Navigate to General settings.

        Returns:
            GeneralSettingsPage instance.
        """
        from .general_settings import GeneralSettingsPage

        self.scroll_to_element(self.GENERAL_CELL)
        self.click(self.GENERAL_CELL)
        return GeneralSettingsPage(self.driver)

    def go_to_display_brightness(self) -> DisplaySettingsPage:
        """
        Navigate to Display & Brightness settings.

        Returns:
            DisplaySettingsPage instance.
        """
        from appium.webdriver.common.appiumby import AppiumBy

        from .display_settings import DisplaySettingsPage

        # Display & Brightness is below the fold and needs scrolling
        # Scroll down until we find it
        for _ in range(5):
            try:
                element = self.driver.find_element(
                    AppiumBy.IOS_PREDICATE, "name == 'com.apple.settings.displayAndBrightness'"
                )
                element.click()
                return DisplaySettingsPage(self.driver)
            except (NoSuchElementException, StaleElementReferenceException):
                self.scroll_down()

        # Final attempt with wait
        self.click(self.DISPLAY_BRIGHTNESS_CELL)
        return DisplaySettingsPage(self.driver)

    def go_to_accessibility(self) -> None:
        """Navigate to Accessibility settings."""
        self.scroll_to_element(self.ACCESSIBILITY_CELL)
        self.click(self.ACCESSIBILITY_CELL)

    def go_to_notifications(self) -> None:
        """Navigate to Notifications settings."""
        self.scroll_to_element(self.NOTIFICATIONS_CELL)
        self.click(self.NOTIFICATIONS_CELL)

    def go_to_screen_time(self) -> None:
        """Navigate to Screen Time settings."""
        self.scroll_to_element(self.SCREEN_TIME_CELL)
        self.click(self.SCREEN_TIME_CELL)

    # -------------------------------------------------------------------------
    # Navigation Methods - Privacy & Security Section
    # -------------------------------------------------------------------------

    def go_to_privacy(self) -> None:
        """Navigate to Privacy & Security settings."""
        self.scroll_to_element(self.PRIVACY_CELL)
        self.click(self.PRIVACY_CELL)

    def go_to_face_id(self) -> None:
        """Navigate to Face ID & Passcode settings."""
        self.scroll_to_element(self.FACE_ID_CELL)
        self.click(self.FACE_ID_CELL)

    # -------------------------------------------------------------------------
    # Navigation Methods - Other Sections
    # -------------------------------------------------------------------------

    def go_to_battery(self) -> None:
        """Navigate to Battery settings."""
        self.scroll_to_element(self.BATTERY_CELL)
        self.click(self.BATTERY_CELL)

    def go_to_siri(self) -> None:
        """Navigate to Siri & Search settings."""
        self.scroll_to_element(self.SIRI_CELL)
        self.click(self.SIRI_CELL)

    # -------------------------------------------------------------------------
    # Utility Methods
    # -------------------------------------------------------------------------

    def get_visible_settings_cells(self) -> list[WebElement]:
        """
        Get all visible settings cells.

        Returns:
            List of cell WebElements.
        """
        cells_locator = (
            self.By.IOS_CLASS_CHAIN,
            "**/XCUIElementTypeTable/XCUIElementTypeCell",
        )
        return self.find_elements(cells_locator)

    def scroll_to_bottom(self) -> None:
        """Scroll to the bottom of settings list."""
        for _ in range(10):
            self.scroll_down()

    def scroll_to_top(self) -> None:
        """Scroll to the top of settings list."""
        for _ in range(10):
            self.scroll_up()
