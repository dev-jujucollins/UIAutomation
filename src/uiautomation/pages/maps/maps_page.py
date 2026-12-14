"""Maps controls observed on the English iOS 27 simulator."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from typing import Literal, cast

from appium.webdriver.webdriver import WebDriver
from appium.webdriver.webelement import WebElement
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException

from ...drivers.ios_driver import SystemApps
from ..base_page import BasePage
from ..system_prompts import answer_system_prompt

LOGGER = logging.getLogger(__name__)
ETA_SHEET = "Get Notified When Friends Share Their ETAs"
# What dismiss_known_onboarding does on each successive call while one sheet stays open.
# A sheet's own buttons come first. Maps has been seen ignoring "Not Now" on the ETA
# sheet for 45 s, so other ways out follow, each given a second call to take effect.
STUCK_SHEET_STEPS = (
    "tap its button",
    "tap its button",
    "swipe down",
    "wait",
    "tap its button by position",
    "wait",
    "Enable Notifications, then decline",
    "wait",
    "wait",
)


class MapsPage(BasePage):
    """Exercise Maps search, route previews, and simulated navigation."""

    SEARCH = (BasePage.By.ACCESSIBILITY_ID, "MapsSearchTextField")
    HOME = (BasePage.By.ACCESSIBILITY_ID, "HomeView")
    PLACE = (BasePage.By.ACCESSIBILITY_ID, "PlaceHeaderView")
    DIRECTIONS = (BasePage.By.ACCESSIBILITY_ID, "ActionRowItemTypeDirections")
    ROUTE = (BasePage.By.ACCESSIBILITY_ID, "IOSRoutePlanningOverview")
    # iOS 27.2 replaced CardButtonTypeClose with "close" (place) and "CloseButton" (directions).
    CARD_CLOSE = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeButton' AND name IN {'CardButtonTypeClose', 'close', 'CloseButton'}",
    )
    SEARCH_CLOSE = (BasePage.By.ACCESSIBILITY_ID, "Close")
    SEARCH_SUBMIT = (BasePage.By.ACCESSIBILITY_ID, "Search")
    SEARCH_SUGGESTIONS = (
        BasePage.By.IOS_CLASS_CHAIN,
        '**/XCUIElementTypeButton[`name == "MultiTextView"`]',
    )
    WAYPOINTS = (BasePage.By.ACCESSIBILITY_ID, "WaypointNameText")
    WAYPOINT_SEARCH = (BasePage.By.ACCESSIBILITY_ID, "WaypointSearchField")
    WAYPOINT_RESULTS = (
        BasePage.By.IOS_CLASS_CHAIN,
        '**/XCUIElementTypeTable[`name == "RouteSearchResultsTableView"`]'
        '/**/XCUIElementTypeButton[`name == "MultiTextView"`]',
    )
    RECENTER = (BasePage.By.ACCESSIBILITY_ID, "UserLocationButton")
    MY_LOCATION = (BasePage.By.ACCESSIBILITY_ID, "My Location")
    APPLE_PARK_NEARBY = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeOther' AND label BEGINSWITH 'Apple Park Visitor Center'",
    )
    ROUTE_SUMMARY = (
        BasePage.By.IOS_CLASS_CHAIN,
        '**/XCUIElementTypeOther[`name == "RoutePlanningCell"`]'
        '/XCUIElementTypeStaticText[`name BEGINSWITH "TitleLabel-SubtitleLabel"`]',
    )
    ROUTE_SUMMARY_LEGACY = (
        BasePage.By.IOS_CLASS_CHAIN,
        '**/XCUIElementTypeOther[`name == "RoutePlanningCell"`]'
        '/XCUIElementTypeOther[`name BEGINSWITH "TitleLabel-SubtitleLabel"`]',
    )
    STEPS_BUTTON = (BasePage.By.ACCESSIBILITY_ID, "StepsLabel-StepsLabel")
    STEP_LIST = (BasePage.By.ACCESSIBILITY_ID, "RouteStepListCollectionView")
    STEP_DETAILS = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeButton' AND name == 'NavigationCell' AND label == 'Details'",
    )
    NAV_TRAY = (BasePage.By.ACCESSIBILITY_ID, "NavTray")
    NAV_MANEUVER = (BasePage.By.ACCESSIBILITY_ID, "NavManeuverSignView")
    NAV_DESTINATION = (BasePage.By.ACCESSIBILITY_ID, "DefaultLabel")
    NAV_GRABBER = (BasePage.By.ACCESSIBILITY_ID, "Card grabber")
    END_ROUTE = (
        BasePage.By.IOS_PREDICATE,
        "type == 'XCUIElementTypeButton' AND label == 'End Route'",
    )
    HEALTH_LOCATORS = ("SEARCH", "HOME", "RECENTER")
    MODES = {"drive": "DriveButton", "walk": "WalkButton"}
    NETWORK_TIMEOUT = 45

    def _visible(self, locator: tuple[str, str]) -> WebElement | None:
        """Find a visible match, ignoring stale controls during transitions."""
        for element in self.driver.find_elements(*locator):
            try:
                if element.is_displayed():
                    return element
            except StaleElementReferenceException:
                continue
        return None

    def __init__(self, driver: WebDriver) -> None:
        super().__init__(driver)
        # Calls so far on each sheet that is still open, and the last step taken on it.
        self._sheet_attempts: dict[str, int] = {}
        self._sheet_last_step: dict[str, str] = {}
        self._resumed_for_eta = False

    def dismiss_known_onboarding(self, permission: Literal["allow", "deny"] = "deny") -> bool:
        """Dismiss only recognized Maps prompts; leave unexpected alerts to fail.

        A known sheet that stays open after its own button is tapped twice is closed
        another way (see STUCK_SHEET_STEPS), and the step that worked is logged.
        """
        if answer_system_prompt(self.driver, "Maps", permission):
            return True
        for heading, buttons in (
            (ETA_SHEET, ("Dismiss", "Not Now")),
            ("EnrichmentWarmingSheetGraphic_Light", ("Continue",)),
            ("Choose Your Route Options", ("xmark.circle.fill",)),
        ):
            if not self._visible((self.By.ACCESSIBILITY_ID, heading)):
                attempts = self._sheet_attempts.pop(heading, 0)
                last_step = self._sheet_last_step.pop(heading, None)
                if attempts > 2 and last_step is not None:
                    LOGGER.warning("Maps sheet %r closed after: %s", heading, last_step)
                continue
            attempt = self._sheet_attempts.get(heading, 0)
            self._sheet_attempts[heading] = attempt + 1
            if attempt >= len(STUCK_SHEET_STEPS):
                if heading == ETA_SHEET and not self._resumed_for_eta:
                    self._resume_after_eta_sheet(permission)
                    return True
                raise AssertionError(
                    f"Maps sheet {heading!r} stayed open after {attempt} attempts: "
                    + ", ".join(dict.fromkeys(STUCK_SHEET_STEPS))
                )
            step = STUCK_SHEET_STEPS[attempt]
            if attempt >= 2 and step != "wait":
                LOGGER.warning(
                    "Maps sheet %r is still open after %d attempts; trying: %s",
                    heading,
                    attempt,
                    step,
                )
            self._take_sheet_step(heading, buttons, step)
            return True
        return False

    def _resume_after_eta_sheet(self, permission: Literal["allow", "deny"]) -> None:
        """Expose a blocked widget prompt once, even if the sheet arrived during search."""
        self._resumed_for_eta = True
        LOGGER.warning("Checking for a pending system prompt behind the Maps ETA sheet")
        self.driver.execute_script("mobile: pressButton", {"name": "home"})
        try:
            answer_system_prompt(self.driver, "Maps", permission)
        finally:
            self.driver.activate_app(SystemApps.MAPS.value)
        self._sheet_attempts.pop(ETA_SHEET, None)
        self._sheet_last_step.pop(ETA_SHEET, None)

    def _take_sheet_step(self, heading: str, buttons: tuple[str, ...], step: str) -> None:
        """Carry out one step of STUCK_SHEET_STEPS on an open sheet."""
        if step == "wait":
            return
        self._sheet_last_step[heading] = step
        if step == "swipe down":
            self.driver.execute_script("mobile: swipe", {"direction": "down"})
            return
        if step == "Enable Notifications, then decline":
            # The notification prompt that follows is declined by answer_system_prompt
            # on the next call. Other sheets have no such button, so they just wait.
            control = self._visible((self.By.ACCESSIBILITY_ID, "Enable Notifications"))
            if heading == ETA_SHEET and control is not None:
                control.click()
            return
        for button in buttons:
            control = self._visible((self.By.ACCESSIBILITY_ID, button))
            if control is None:
                continue
            if step == "tap its button by position":
                rect = control.rect
                self.driver.execute_script(
                    "mobile: tap",
                    {"x": rect["x"] + rect["width"] / 2, "y": rect["y"] + rect["height"] / 2},
                )
            else:
                control.click()
            return
        raise AssertionError(f"Known Maps sheet has no dismiss control: {heading}")

    def ready_control(
        self, locator: tuple[str, str], permission: Literal["allow", "deny"] = "deny"
    ) -> WebElement:
        """Wait through known onboarding and asynchronous service responses."""

        def ready(_: object) -> WebElement | None:
            if self.dismiss_known_onboarding(permission):
                return None
            return self._visible(locator)

        return cast(
            WebElement,
            self._get_wait(self.NETWORK_TIMEOUT).until(ready, f"Maps never showed {locator[1]}"),
        )

    def wait_until_ready(self, permission: Literal["allow", "deny"] = "deny") -> None:
        """Require a home card and usable search field."""

        # Check for onboarding once per poll, then require both controls together.
        def ready(_: object) -> bool:
            if self.dismiss_known_onboarding(permission):
                return False
            return bool(self._visible(self.HOME) and self._visible(self.SEARCH))

        self._get_wait(self.NETWORK_TIMEOUT).until(ready)

    def recenter_at_apple_park(self) -> None:
        """Center the map on simulated location and require nearby Apple Park."""
        self.ready_control(self.RECENTER, "allow").click()
        self.ready_control(self.MY_LOCATION, "allow")
        self.ready_control(self.APPLE_PARK_NEARBY, "allow")

    def query(self) -> str:
        """Read query, normalizing UIKit placeholder values."""
        field = self.find_element(self.SEARCH)
        value = field.get_attribute("value")
        if value is None or value == field.get_attribute("placeholderValue"):
            return ""
        if not isinstance(value, str):
            raise AssertionError("Maps query returned a non-text value")
        return value

    def edit_search(self, query: str) -> None:
        """Replace query without selecting a suggestion or submitting it."""
        field = self.ready_control(self.SEARCH)
        field.click()
        field.clear()
        if query:
            field.send_keys(query)
        self._get_wait(None).until(lambda _: self.query() == query)

    def search_place(self, query: str, expected_name: str) -> None:
        """Submit a specific query and require its expected place card."""
        self.edit_search(query)

        def submit(_: object) -> WebElement | None:
            if self.dismiss_known_onboarding():
                return None
            keyboard_search = self._visible(self.SEARCH_SUBMIT)
            if keyboard_search:
                return keyboard_search
            for suggestion in self.driver.find_elements(*self.SEARCH_SUGGESTIONS):
                try:
                    if not suggestion.is_displayed():
                        continue
                    label = suggestion.get_attribute("label")
                except StaleElementReferenceException:
                    continue
                if (
                    isinstance(label, str)
                    and label.startswith(f"{expected_name},")
                    and "Search Nearby" not in label
                ):
                    return suggestion
            return None

        cast(WebElement, self._get_wait(self.NETWORK_TIMEOUT).until(submit)).click()
        self.assert_place(expected_name)

    def assert_place(self, expected_name: str) -> None:
        """Verify place identity and available Directions action."""
        header = self.ready_control(self.PLACE)
        label = header.get_attribute("label")
        assert isinstance(label, str) and label.split(",", 1)[0] == expected_name, label
        self.ready_control(self.DIRECTIONS)

    def open_directions(self) -> None:
        """Open route planning from the current place card."""
        self.ready_control(self.DIRECTIONS).click()
        self.ready_control(self.ROUTE)

    def choose_waypoint(
        self, row: Literal["Choose an origin", "Add Stop"], place: str, city: str
    ) -> None:
        """Edit the named planner row and select the matching place in this city."""
        # The first tappable row can be the destination even when the origin is blank.
        self.ready_control(
            (self.By.IOS_PREDICATE, f"name == 'WaypointNameText' AND label == '{row}'")
        ).click()
        field = self.ready_control(self.WAYPOINT_SEARCH)
        field.click()
        field.send_keys(f"{place} {city}")

        def match(_: object) -> WebElement | None:
            if self.dismiss_known_onboarding():
                return None
            for result in self.driver.find_elements(*self.WAYPOINT_RESULTS):
                try:
                    if not result.is_displayed():
                        continue
                    label = result.get_attribute("label")
                except StaleElementReferenceException:
                    continue
                if isinstance(label, str):
                    title, *details = label.split(", ")
                    if title == place and city in details and "Search Nearby" not in details:
                        return result
            return None

        result = self._get_wait(self.NETWORK_TIMEOUT).until(
            match, f"Maps never offered {place} in {city} for {row}"
        )
        cast(WebElement, result).click()
        self.ready_control(self.ROUTE)

    def waypoints(self) -> list[str]:
        """Read ordered endpoint labels, excluding the Add Stop affordance."""
        labels = []
        for element in self.driver.find_elements(*self.WAYPOINTS):
            if element.is_displayed():
                label = element.get_attribute("label")
                if label != "Add Stop":
                    labels.append(str(label))
        return labels

    def require_waypoints(self, *expected: str) -> None:
        """Wait for the exact ordered route, including any return stop."""
        actual: list[str] = []

        def matches(_: object) -> bool:
            nonlocal actual
            try:
                actual = self.waypoints()
            except StaleElementReferenceException:
                return False
            return actual == list(expected)

        try:
            self._get_wait(None).until(matches)
        except TimeoutException as error:
            raise AssertionError(f"Expected Maps stops {list(expected)}, found {actual}") from error

    @staticmethod
    def _metrics(label: str) -> tuple[str, str] | None:
        """Read positive travel time and distance, ignoring ETA and route badges."""
        duration = re.search(r"(\d+(?:\.\d+)?)\s*(?:min|hr|hour|day)\b", label)
        distance = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:mi|km|ft|m)\b", label)
        if (
            duration
            and float(duration[1]) > 0
            and distance
            and float(distance[1].replace(",", "")) > 0
        ):
            return duration[0], distance[0]
        return None

    @staticmethod
    def valid_summary(label: str) -> bool:
        """Require positive duration and distance without fixing live ETA values."""
        return MapsPage._metrics(label) is not None

    def route_summary(self, *, previous: str | None = None) -> str:
        """Wait for a valid route, rejecting a previous mode's lingering metrics."""
        old_metrics = self._metrics(previous) if previous else None

        def summary(_: object) -> str | bool:
            if self.dismiss_known_onboarding():
                return False
            for locator in (self.ROUTE_SUMMARY, self.ROUTE_SUMMARY_LEGACY):
                try:
                    element = self._visible(locator)
                    label = element.get_attribute("label") if element else None
                except StaleElementReferenceException:
                    return False
                if (
                    isinstance(label, str)
                    and (metrics := self._metrics(label))
                    and metrics != old_metrics
                ):
                    return label
            return False

        return str(
            self._get_wait(self.NETWORK_TIMEOUT).until(
                summary, f"Maps never showed fresh route time and distance (previous: {previous!r})"
            )
        )

    def open_steps(self, destination: str) -> str:
        """Check the first maneuver and destination in preview or My Location guidance."""
        self.ready_control(self.STEPS_BUTTON).click()
        self.ready_control(self.NAV_TRAY)
        tray_label = self.ready_control(self.NAV_DESTINATION).get_attribute("label")
        assert isinstance(tray_label, str) and tray_label.startswith(f"To {destination},"), (
            tray_label
        )
        maneuver = self.ready_control(self.NAV_MANEUVER).get_attribute("label")
        assert isinstance(maneuver, str) and maneuver.strip(), maneuver
        return maneuver

    def _expand_tray(self) -> None:
        """Open a collapsed tray without toggling an already open one."""
        if not self._visible(self.END_ROUTE):
            self.ready_control(self.NAV_GRABBER).click()

    @staticmethod
    def _step_legs(source: str) -> tuple[list[str], list[int]]:
        """Read stops and maneuver counts from the same Details snapshot."""
        steps = ET.fromstring(source).find(
            ".//XCUIElementTypeCollectionView[@name='RouteStepListCollectionView'][@visible='true']"
        )
        stops: list[str] = []
        counts: list[int] = []
        if steps is None:
            return stops, counts

        maneuvers = 0
        for cell in steps.findall("XCUIElementTypeCell"):
            if cell.get("name") == "RouteStepWaypointCollectionCell":
                if stops:
                    counts.append(maneuvers)
                title = cell.find(".//XCUIElementTypeStaticText[@name='PrimaryTextLabel']")
                stops.append(title.get("label", "") if title is not None else "")
                maneuvers = 0
            elif cell.get("name") == "RouteStepManeuverCollectionCell":
                turn = cell.find(".//XCUIElementTypeStaticText[@name='SecondaryTextLabel']")
                if turn is not None and turn.get("label", "").strip():
                    maneuvers += 1
        return stops, counts

    def require_step_details(self, *expected: str) -> None:
        """Open Details and require instructions between each pair of stops in order."""
        self._expand_tray()
        self.ready_control(self.STEP_DETAILS).click()
        self.ready_control(self.STEP_LIST)
        stops: list[str] = []
        counts: list[int] = []

        def complete(_: object) -> bool:
            nonlocal stops, counts
            stops, counts = self._step_legs(self.get_page_source())
            return stops == list(expected) and bool(counts) and all(counts)

        try:
            self._get_wait(None).until(complete)
        except TimeoutException as error:
            raise AssertionError(
                f"Expected Maps instructions between {list(expected)}, "
                f"found stops {stops} with maneuvers per leg {counts}"
            ) from error

    def end_navigation(self) -> None:
        """Close Details and end the preview or active route, even after a failed check."""
        if self._visible(self.STEP_LIST):
            self.ready_control(self.CARD_CLOSE).click()
            self.ready_control(self.NAV_TRAY)
        if not self._visible(self.NAV_TRAY):
            return
        self._expand_tray()
        self.ready_control(self.END_ROUTE).click()
        self.ready_control(self.PLACE)

    def select_mode(self, mode: Literal["drive", "walk"], *, previous: str | None = None) -> str:
        """Select a mode once and wait for its preview to finish updating."""
        locator = (self.By.ACCESSIBILITY_ID, self.MODES[mode])
        button = self.ready_control(locator)
        if button.get_attribute("value") != "1":
            button.click()

        def selected(_: object) -> bool:
            try:
                control = self._visible(locator)
                return control is not None and control.get_attribute("value") == "1"
            except StaleElementReferenceException:
                return False

        self._get_wait(None).until(selected, f"Maps never selected {mode}")
        return self.route_summary(previous=previous)

    def close_to_home(self) -> None:
        """Dismiss owned route/place/search sheets with a bounded cleanup loop."""
        closed = 0

        def at_home(_: object) -> bool:
            nonlocal closed
            # Only actual close taps count against the card limit.
            if self.dismiss_known_onboarding():
                return False
            close = self._visible(self.CARD_CLOSE) or self._visible(self.SEARCH_CLOSE)
            if close is None:
                return bool(self._visible(self.HOME) and self._visible(self.SEARCH))
            if closed >= 6:
                raise AssertionError("Maps cleanup exceeded six sheet dismissals")
            closed += 1
            try:
                close.click()
            except StaleElementReferenceException:
                pass  # A closing card can disappear between lookup and tap.
            return False

        self._get_wait(self.NETWORK_TIMEOUT).until(at_home, "Maps cleanup did not reach home")
