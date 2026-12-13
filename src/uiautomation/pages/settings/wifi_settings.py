"""
Settings App - Wi-Fi Settings Page Object
"""

from appium.webdriver.common.appiumby import AppiumBy
from appium.webdriver.webdriver import WebDriver
from appium.webdriver.webelement import WebElement
from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException

from ...utils.locators import predicate_literal
from ..base_page import BasePage


class WifiSettingsPage(BasePage):
    """
    Page object for Wi-Fi settings screen.

    Provides methods to interact with Wi-Fi settings including
    toggling Wi-Fi, connecting to networks, and viewing network details.
    """

    # Note: iOS uses a non-breaking hyphen (Wi‑Fi) in some places,
    # including the Wi-Fi switch name
    WIFI_SWITCH = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeSwitch' AND (name CONTAINS 'Wi-Fi' OR name CONTAINS 'Wi‑Fi')",
    )
    WIFI_HEADER = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeStaticText' AND value == 'Wi-Fi' AND label == 'Wi-Fi'",
    )

    # Network list header is "Networks" (not "NETWORKS")
    NETWORKS_SECTION = (
        BasePage.By.IOS_PREDICATE,
        "name == 'Networks' OR name == 'NETWORKS'",
    )
    MY_NETWORKS_SECTION = (BasePage.By.ACCESSIBILITY_ID, "MY NETWORKS")
    OTHER_NETWORKS = (BasePage.By.ACCESSIBILITY_ID, "Other...")

    # Currently connected network indicator
    CONNECTED_CHECKMARK = (BasePage.By.ACCESSIBILITY_ID, "Selected")

    # Network detail screen
    FORGET_NETWORK_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "Forget This Network")
    IP_ADDRESS_CELL = (BasePage.By.ACCESSIBILITY_ID, "IP Address")
    ROUTER_CELL = (BasePage.By.ACCESSIBILITY_ID, "Router")

    # Join network dialog
    NETWORK_NAME_FIELD = (BasePage.By.ACCESSIBILITY_ID, "Name")
    PASSWORD_FIELD = (BasePage.By.ACCESSIBILITY_ID, "Password")
    JOIN_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "Join")
    CANCEL_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "Cancel")

    # Navigation bar back button, labeled Settings
    BACK_BUTTON = (
        BasePage.By.IOS_PREDICATE,
        "name == 'BackButton' OR (type == 'XCUIElementTypeButton' AND label == 'Settings')",
    )

    def __init__(self, driver: WebDriver):
        """Initialize Wi-Fi settings page."""
        super().__init__(driver)

    def is_on_wifi_page(self) -> bool:
        """
        Check if currently on Wi-Fi settings page.

        Returns:
            True if on Wi-Fi page.
        """
        # Check for Wi-Fi header text or switch
        return self.is_element_visible(self.WIFI_HEADER) or self.is_element_visible(
            self.WIFI_SWITCH
        )

    # -------------------------------------------------------------------------
    # Wi-Fi Toggle
    # -------------------------------------------------------------------------

    def is_wifi_enabled(self) -> bool:
        """
        Check if Wi-Fi is enabled.

        Returns:
            True if Wi-Fi is on.
        """
        # Re-find the element each time to avoid stale element issues
        # after toggling the switch (Settings refreshes the UI)
        element = self.find_element(self.WIFI_SWITCH, timeout=5)
        value = element.get_attribute("value")
        if value not in ("0", "1"):
            raise ValueError(f"Invalid Wi-Fi switch value: {value!r}")
        return value == "1"

    def toggle_wifi(self) -> None:
        """Toggle Wi-Fi and confirm the new state after the page refreshes."""
        self.set_switch_state(self.WIFI_SWITCH, not self.is_wifi_enabled())

    def enable_wifi(self) -> None:
        """Enable Wi-Fi if not already enabled."""
        self.set_switch_state(self.WIFI_SWITCH, True)

    def disable_wifi(self) -> None:
        """Disable Wi-Fi if not already disabled."""
        self.set_switch_state(self.WIFI_SWITCH, False)

    # -------------------------------------------------------------------------
    # Network Discovery
    # -------------------------------------------------------------------------

    def get_available_networks(self) -> list[str]:
        """
        Get list of available Wi-Fi network names.

        Returns:
            List of network SSIDs.
        """
        if not self.is_wifi_enabled():
            return []

        # Try to find the Networks section, scroll if needed
        if not self.is_element_present(self.NETWORKS_SECTION, timeout=3):
            self.scroll_down()

        # Get all cells that look like network entries
        # Network cells have names like "NetworkName, Secure network, Signal strength..."
        network_cells = (
            self.By.IOS_PREDICATE,
            "type == 'XCUIElementTypeCell' AND label CONTAINS 'network'",
        )
        cells = self.find_elements(network_cells, timeout=5)

        networks = []
        for cell in cells:
            try:
                # Get the label attribute which contains the network name
                label = cell.get_attribute("label")
                if label and label not in ["Other...", "Ask to Join Networks", "Wi-Fi"]:
                    # Clean up the label - remove status indicators
                    # Format: "NetworkName, Secure network, Signal strength X of 3 bars"
                    if isinstance(label, str):
                        network_name = label.split(",")[0].strip()
                        if network_name and network_name not in networks:
                            networks.append(network_name)
            except StaleElementReferenceException:
                continue

        return networks

    def get_connected_network(self) -> str | None:
        """
        Get the name of the currently connected network.

        Returns:
            Network name or None if not connected.
        """
        if not self.is_wifi_enabled():
            return None

        network_cells = (
            self.By.IOS_PREDICATE,
            "type == 'XCUIElementTypeCell' AND label CONTAINS 'Signal strength'",
        )
        cells = self.find_elements(network_cells, timeout=3)
        for cell in cells:
            if not self._is_selected_network_cell(cell):
                continue

            label = cell.get_attribute("label")
            if label and isinstance(label, str):
                return label.split(",")[0].strip()

        return None

    def is_connected_to_network(self, network_name: str) -> bool:
        """
        Check if connected to a specific network.

        Args:
            network_name: The network SSID to check.

        Returns:
            True if connected to the specified network.
        """
        connected = self.get_connected_network()
        return connected is not None and connected.lower() == network_name.lower()

    # -------------------------------------------------------------------------
    # Network Connection
    # -------------------------------------------------------------------------

    def select_network(self, network_name: str) -> bool:
        """
        Select a network from the list.

        Args:
            network_name: The network SSID to select.

        Returns:
            True if network was found and selected.
        """
        network_cell = self._network_cell_locator(network_name)

        # Try to find and click the network
        if self.scroll_to_element(network_cell):
            self.click(network_cell)
            return True
        return False

    def connect_to_network(self, network_name: str, password: str | None = None) -> bool:
        """
        Connect to a Wi-Fi network.

        Args:
            network_name: The network SSID.
            password: Network password (if required).

        Returns:
            True if connection was initiated.
        """
        if not self.select_network(network_name):
            return False

        # If password field appears, enter password
        if password and self.is_element_present(self.PASSWORD_FIELD, timeout=3):
            self.send_keys(self.PASSWORD_FIELD, password)
            self.click(self.JOIN_BUTTON)

        return True

    def join_other_network(self, network_name: str, password: str, security: str = "WPA2") -> None:
        """
        Join a hidden or unlisted network.

        Args:
            network_name: The network SSID.
            password: Network password.
            security: Security type (WPA2, WPA3, etc.).
        """
        self.scroll_to_element(self.OTHER_NETWORKS)
        self.click(self.OTHER_NETWORKS)

        # Enter network details
        self.send_keys(self.NETWORK_NAME_FIELD, network_name)

        # Select security type
        security_cell = (self.By.ACCESSIBILITY_ID, "Security")
        self.click(security_cell)
        security_option = (self.By.ACCESSIBILITY_ID, security)
        self.click(security_option)
        self.tap_back_button()

        # Enter password
        self.send_keys(self.PASSWORD_FIELD, password)
        self.click(self.JOIN_BUTTON)

    # -------------------------------------------------------------------------
    # Network Details
    # -------------------------------------------------------------------------

    def open_network_details(self, network_name: str) -> bool:
        """
        Open the details/info screen for a network.

        Args:
            network_name: The network SSID.

        Returns:
            True if details screen opened.
        """
        network_cell = self._network_cell_locator(network_name)
        if self.scroll_to_element(network_cell):
            cell = self.find_element(network_cell, timeout=2)
            try:
                info_button = cell.find_element(
                    AppiumBy.IOS_PREDICATE,
                    "type == 'XCUIElementTypeButton' AND name == 'More Info'",
                )
                info_button.click()
                return True
            except NoSuchElementException:
                return False
        return False

    def _network_cell_locator(self, network_name: str) -> tuple[str, str]:
        """Build a locator for a specific network cell."""
        return (
            self.By.IOS_PREDICATE,
            "type == 'XCUIElementTypeCell' AND "
            f"(label == {predicate_literal(network_name)} OR "
            f"label BEGINSWITH {predicate_literal(network_name + ', ')})",
        )

    def _is_selected_network_cell(self, cell: WebElement) -> bool:
        """Return True when the cell represents the currently selected network."""
        for attribute in ("selected", "value"):
            attr_value = cell.get_attribute(attribute)
            if isinstance(attr_value, str) and attr_value.lower() in {"1", "true", "selected"}:
                return True

        label = cell.get_attribute("label")
        if isinstance(label, str) and "Selected" in label:
            return True

        try:
            cell.find_element(
                AppiumBy.IOS_PREDICATE,
                "type == 'XCUIElementTypeImage' AND name == 'Selected'",
            )
            return True
        except NoSuchElementException:
            return False

    def forget_current_network(self) -> bool:
        """
        Forget the currently connected network.
        Must be on network details screen.

        Returns:
            True if network was forgotten.
        """
        if self.is_element_present(self.FORGET_NETWORK_BUTTON):
            self.click(self.FORGET_NETWORK_BUTTON)
            # Confirm forget action
            confirm = (self.By.ACCESSIBILITY_ID, "Forget")
            if self.is_element_present(confirm, timeout=3):
                self.click(confirm)
            return True
        return False

    def get_ip_address(self) -> str | None:
        """
        Get the current IP address.
        Must be on network details screen.

        Returns:
            IP address string or None.
        """
        if self.is_element_present(self.IP_ADDRESS_CELL):
            return self.get_attribute(self.IP_ADDRESS_CELL, "value")
        return None

    # -------------------------------------------------------------------------
    # Navigation
    # -------------------------------------------------------------------------

    def go_back_to_settings(self) -> None:
        """Navigate back to main Settings screen."""
        self.click(self.BACK_BUTTON)
