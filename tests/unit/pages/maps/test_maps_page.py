"""Maps assertions, permission decisions, and fixture ownership contracts."""

from unittest.mock import MagicMock, call, patch

import pytest
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.support.wait import WebDriverWait

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.maps import MapsPage
from uiautomation.pages.maps.maps_page import ETA_SHEET, STUCK_SHEET_STEPS
from uiautomation.plugins.fixtures import maps as pytest_plugin


@pytest.mark.parametrize(
    "label,valid",
    [
        ("4 min, 8:42 ETA · 2.7 mi, Fastest", True),
        ("1 hr 4 min, 9:43 ETA · 2.8 mi, 300 feet climb", True),
        ("15 min, 900 m", True),
        ("No routes available", False),
        ("4 min, no distance", False),
        ("2.7 mi", False),
        ("0 min, 2 mi", False),
        ("4 min, 0 mi", False),
        ("Create a Custom Route", False),
    ],
)
def test_route_metrics_reject_errors_and_missing_values(label: str, valid: bool) -> None:
    assert MapsPage.valid_summary(label) is valid


@pytest.mark.parametrize("row", ["Choose an origin", "Add Stop"])
def test_planner_edits_only_the_named_row_and_chooses_the_exact_result(row: str) -> None:
    page = MapsPage(MagicMock())
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    cell, field, planner = MagicMock(), MagicMock(), MagicMock()
    page.ready_control = MagicMock(side_effect=[cell, field, planner])
    stale, lagoon, elsewhere, nearby, expected = [MagicMock() for _ in range(5)]
    stale.is_displayed.side_effect = StaleElementReferenceException()
    lagoon.get_attribute.return_value = "Palace of Fine Arts Lagoon, San Francisco"
    elsewhere.get_attribute.return_value = "Palace of Fine Arts, Mexico City"
    nearby.get_attribute.return_value = "Palace of Fine Arts, San Francisco, Search Nearby"
    expected.get_attribute.return_value = "Palace of Fine Arts, 3601 Lyon Street, San Francisco"
    page.driver.find_elements.return_value = [stale, lagoon, elsewhere, nearby, expected]

    page.choose_waypoint(row, "Palace of Fine Arts", "San Francisco")

    assert page.ready_control.call_args_list == [
        call((page.By.IOS_PREDICATE, f"name == 'WaypointNameText' AND label == '{row}'")),
        call(page.WAYPOINT_SEARCH),
        call(page.ROUTE),
    ]
    cell.click.assert_called_once()
    field.send_keys.assert_called_once_with("Palace of Fine Arts San Francisco")
    page.driver.find_elements.assert_called_once_with(*page.WAYPOINT_RESULTS)
    for ignored in (stale, lagoon, elsewhere, nearby):
        ignored.click.assert_not_called()
    expected.click.assert_called_once()
    page.driver.execute_script.assert_not_called()


@pytest.mark.parametrize(
    "actual",
    [
        ["Choose an origin", "Bridge"],
        ["Palace", "Bridge"],
        ["Palace", "Palace", "Bridge"],
        ["Palace", "Bridge", "Choose an origin"],
    ],
)
def test_incomplete_or_misordered_round_trip_fails(actual: list[str]) -> None:
    page = MapsPage(MagicMock())
    page._wait = WebDriverWait(page.driver, 0)
    page.waypoints = MagicMock(return_value=actual)
    with pytest.raises(AssertionError, match="Expected Maps stops"):
        page.require_waypoints("Palace", "Bridge", "Palace")


def test_return_stop_preserves_duplicate_origin_and_ignores_add_stop() -> None:
    page = MapsPage(MagicMock())
    page._wait = WebDriverWait(page.driver, 1, 0.001)
    stale = MagicMock()
    stale.is_displayed.side_effect = StaleElementReferenceException()
    labels = ["Palace", "Bridge", "Palace", "Add Stop"]
    rows = [MagicMock() for _ in labels]
    for row, label in zip(rows, labels, strict=True):
        row.get_attribute.return_value = label
    page.driver.find_elements.side_effect = [[stale], rows]
    page.require_waypoints("Palace", "Bridge", "Palace")


@pytest.mark.parametrize("selected", [True, False])
def test_mode_taps_at_most_once_and_waits_for_updated_metrics(selected: bool) -> None:
    page = MapsPage(MagicMock())
    page._get_wait = MagicMock(return_value=WebDriverWait(page.driver, 1, 0.001))
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    button, current, summary = MagicMock(), MagicMock(), MagicMock()
    button.get_attribute.return_value = "1" if selected else None
    current.get_attribute.side_effect = [None, "1"]
    page.ready_control = MagicMock(return_value=button)
    page._visible = MagicMock(side_effect=[current, current, summary, None, summary])
    # A different arrival clock or route badge alone cannot prove a new preview.
    summary.get_attribute.side_effect = ["3 min, 9:01 ETA · 1.8 mi", "42 min, 1.7 mi"]
    assert (
        page.select_mode("walk", previous="3 min, 9:00 ETA · 1.8 mi, Fastest") == "42 min, 1.7 mi"
    )
    assert button.click.call_count == int(not selected)
    assert summary.get_attribute.call_count == 2


@pytest.mark.parametrize("permission", ["allow", "deny"])
def test_alerts_use_shared_prompt_table_with_permission(permission: str) -> None:
    page = MapsPage(MagicMock())
    with patch(
        "uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=True
    ) as answer:
        assert page.dismiss_known_onboarding(permission)
    answer.assert_called_once_with(page.driver, "Maps", permission)


def test_unexpected_alert_fails_without_accepting() -> None:
    page = MapsPage(MagicMock())
    alert = MagicMock()
    alert.get_attribute.return_value = "Unexpected account prompt"
    page.driver.find_elements.return_value = [alert]
    with pytest.raises(AssertionError, match="Unexpected Maps alert"):
        page.dismiss_known_onboarding()
    alert.find_element.assert_not_called()


def test_route_options_tip_is_dismissed_only_when_present() -> None:
    page = MapsPage(MagicMock())
    page.driver.find_elements.return_value = []
    close = MagicMock()
    page._visible = MagicMock(
        side_effect=lambda locator: close
        if locator[1] in ("Choose Your Route Options", "xmark.circle.fill")
        else None
    )
    assert page.dismiss_known_onboarding()
    close.click.assert_called_once()


def test_eta_notifications_sheet_uses_current_dismiss_button() -> None:
    page = MapsPage(MagicMock())
    page.driver.find_elements.return_value = []
    dismiss = MagicMock()
    page._visible = MagicMock(
        side_effect=lambda locator: dismiss
        if locator[1] in ("Get Notified When Friends Share Their ETAs", "Dismiss")
        else None
    )
    assert page.dismiss_known_onboarding()
    dismiss.click.assert_called_once()


def test_recenter_requires_my_location_and_apple_park_landmark() -> None:
    page = MapsPage(MagicMock())
    page.ready_control = MagicMock()
    page.recenter_at_apple_park()
    assert [call.args for call in page.ready_control.call_args_list] == [
        (page.RECENTER, "allow"),
        (page.MY_LOCATION, "allow"),
        (page.APPLE_PARK_NEARBY, "allow"),
    ]
    page.ready_control.return_value.click.assert_called_once()


def test_search_uses_keyboard_submit_when_visible() -> None:
    page = MapsPage(MagicMock())
    page.edit_search = MagicMock()
    page.assert_place = MagicMock()
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    submit = MagicMock()
    page._visible = MagicMock(return_value=submit)
    page.search_place("Golden Gate Bridge San Francisco", "Golden Gate Bridge")
    submit.click.assert_called_once()
    page.driver.find_elements.assert_not_called()


def test_search_uses_exact_title_suggestion_when_keyboard_hidden() -> None:
    page = MapsPage(MagicMock())
    page.edit_search = MagicMock()
    page.assert_place = MagicMock()
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    page._visible = MagicMock(return_value=None)
    stale, unrelated, expected = MagicMock(), MagicMock(), MagicMock()
    stale.is_displayed.side_effect = StaleElementReferenceException()
    unrelated.get_attribute.return_value = "Golden Gate Bridge Bike Rentals, San Francisco"
    expected.get_attribute.return_value = "Golden Gate Bridge, San Francisco, CA"
    page.driver.find_elements.return_value = [stale, unrelated, expected]
    page.search_place("Golden Gate Bridge San Francisco", "Golden Gate Bridge")
    stale.click.assert_not_called()
    unrelated.click.assert_not_called()
    expected.click.assert_called_once()


def test_search_rejects_unrelated_suggestions_when_keyboard_hidden() -> None:
    page = MapsPage(MagicMock())
    page.NETWORK_TIMEOUT = 0
    page.edit_search = MagicMock()
    page.assert_place = MagicMock()
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    page._visible = MagicMock(return_value=None)
    unrelated = MagicMock()
    unrelated.get_attribute.return_value = "Golden Gate Bridge Bike Rentals, San Francisco"
    page.driver.find_elements.return_value = [unrelated]
    with pytest.raises(TimeoutException):
        page.search_place("Golden Gate Bridge San Francisco", "Golden Gate Bridge")
    page.assert_place.assert_not_called()


@pytest.mark.parametrize("locator_name", ["ROUTE_SUMMARY", "ROUTE_SUMMARY_LEGACY"])
def test_route_summary_accepts_current_and_legacy_card_shapes(locator_name: str) -> None:
    page = MapsPage(MagicMock())
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    summary = MagicMock()
    summary.get_attribute.return_value = "1 hr 9 min · 48 mi"
    page._visible = MagicMock(
        side_effect=lambda locator: summary if locator == getattr(page, locator_name) else None
    )
    assert page.route_summary() == "1 hr 9 min · 48 mi"


def test_navigation_requires_destination_and_maneuver() -> None:
    page = MapsPage(MagicMock())
    controls = {
        locator: MagicMock()
        for locator in (page.STEPS_BUTTON, page.NAV_TRAY, page.NAV_DESTINATION, page.NAV_MANEUVER)
    }
    controls[page.NAV_DESTINATION].get_attribute.return_value = "To Golden Gate Bridge, 1 hr 10 min"
    controls[page.NAV_MANEUVER].get_attribute.return_value = "80 ft, Turn right"
    page.ready_control = MagicMock(side_effect=controls.__getitem__)
    assert page.open_steps("Golden Gate Bridge") == "80 ft, Turn right"
    controls[page.STEPS_BUTTON].click.assert_called_once()
    page.ready_control.assert_any_call(page.NAV_TRAY)


def test_navigation_rejects_wrong_destination() -> None:
    page = MapsPage(MagicMock())
    page.ready_control = MagicMock()
    page.ready_control.return_value.get_attribute.return_value = "To Another Place, 10 min"
    with pytest.raises(AssertionError):
        page.open_steps("Golden Gate Bridge")


def _step_snapshot(rows: list[tuple[str, str]], *, visible: bool = True) -> str:
    """Build a small representative Maps Details snapshot."""
    cells = []
    for kind, label in rows:
        primary, secondary = (label, "Street address") if kind == "Waypoint" else ("25 ft", label)
        cells.append(
            f'<XCUIElementTypeCell name="RouteStep{kind}CollectionCell">'
            f'<XCUIElementTypeStaticText name="PrimaryTextLabel" label="{primary}"/>'
            f'<XCUIElementTypeStaticText name="SecondaryTextLabel" label="{secondary}"/>'
            "</XCUIElementTypeCell>"
        )
    return (
        '<AppiumAUT><XCUIElementTypeCollectionView name="RouteStepListCollectionView" '
        f'visible="{str(visible).lower()}">{"".join(cells)}</XCUIElementTypeCollectionView></AppiumAUT>'
    )


PALACE = ("Waypoint", "Palace")
BRIDGE = ("Waypoint", "Bridge")
TURN = ("Maneuver", "Turn right")


def test_step_details_waits_for_both_legs_without_retapping() -> None:
    page = MapsPage(MagicMock())
    page._wait = WebDriverWait(page.driver, 1, 0.001)
    page._visible = MagicMock(return_value=None)
    controls = {key: MagicMock() for key in (page.NAV_GRABBER, page.STEP_DETAILS, page.STEP_LIST)}
    page.ready_control = MagicMock(side_effect=controls.__getitem__)
    rows = [PALACE, TURN, BRIDGE, TURN, TURN, PALACE]
    page.get_page_source = MagicMock(
        side_effect=[
            _step_snapshot(rows, visible=False),
            _step_snapshot(rows[:3]),
            _step_snapshot(rows),
        ]
    )

    page.require_step_details("Palace", "Bridge", "Palace")

    assert page.get_page_source.call_count == 3
    controls[page.NAV_GRABBER].click.assert_called_once()
    controls[page.STEP_DETAILS].click.assert_called_once()
    assert page.ready_control.call_args_list == [
        call(page.NAV_GRABBER),
        call(page.STEP_DETAILS),
        call(page.STEP_LIST),
    ]


@pytest.mark.parametrize(
    "rows",
    [
        [PALACE, BRIDGE, TURN, PALACE],
        [PALACE, TURN, BRIDGE, PALACE, TURN],
        [PALACE, TURN, BRIDGE, ("Maneuver", "  "), PALACE],
        [PALACE, TURN, BRIDGE, TURN],
        [BRIDGE, TURN, PALACE, TURN, PALACE],
    ],
)
def test_step_details_rejects_missing_turns_or_wrong_stops(rows: list[tuple[str, str]]) -> None:
    page = MapsPage(MagicMock())
    page._wait = WebDriverWait(page.driver, 0)
    page._visible = MagicMock(return_value=MagicMock())
    page.ready_control = MagicMock()
    page.get_page_source = MagicMock(return_value=_step_snapshot(rows))

    with pytest.raises(AssertionError, match="maneuvers per leg"):
        page.require_step_details("Palace", "Bridge", "Palace")


def test_end_navigation_closes_details_and_uses_open_tray() -> None:
    page = MapsPage(MagicMock())
    page._visible = MagicMock(return_value=MagicMock())
    controls = {
        key: MagicMock() for key in (page.CARD_CLOSE, page.NAV_TRAY, page.END_ROUTE, page.PLACE)
    }
    page.ready_control = MagicMock(side_effect=controls.__getitem__)
    page.end_navigation()
    controls[page.CARD_CLOSE].click.assert_called_once()
    controls[page.END_ROUTE].click.assert_called_once()
    page.ready_control.assert_called_with(page.PLACE)


def test_end_navigation_uses_owned_route_control() -> None:
    page = MapsPage(MagicMock())
    page._visible = MagicMock(side_effect=lambda key: MagicMock() if key == page.NAV_TRAY else None)
    page.ready_control = MagicMock()
    page.end_navigation()
    assert [call.args[0] for call in page.ready_control.call_args_list] == [
        page.NAV_GRABBER,
        page.END_ROUTE,
        page.PLACE,
    ]


def test_end_navigation_does_nothing_without_active_route() -> None:
    page = MapsPage(MagicMock())
    page._visible = MagicMock(return_value=None)
    page.ready_control = MagicMock()
    page.end_navigation()
    page.ready_control.assert_not_called()


def test_visibility_skips_stale_and_hidden_controls() -> None:
    page = MapsPage(MagicMock())
    stale, hidden, visible = MagicMock(), MagicMock(), MagicMock()
    stale.is_displayed.side_effect = StaleElementReferenceException()
    hidden.is_displayed.return_value = False
    page.driver.find_elements.return_value = [stale, hidden, visible]
    assert page._visible(page.SEARCH) is visible


def test_wrong_place_cannot_pass_as_expected_landmark() -> None:
    page = MapsPage(MagicMock())
    page.ready_control = MagicMock()
    page.ready_control.return_value.get_attribute.return_value = "Wrong bridge, Landmark"
    with pytest.raises(AssertionError):
        page.assert_place("Golden Gate Bridge")


def test_failed_mode_selection_cannot_pass_with_old_summary() -> None:
    page = MapsPage(MagicMock())
    page._wait = WebDriverWait(page.driver, 0)
    page.ready_control = MagicMock()
    page._visible = MagicMock(return_value=None)
    page.route_summary = MagicMock()
    with pytest.raises(TimeoutException):
        page.select_mode("walk")
    page.route_summary.assert_not_called()


def test_unavailable_route_does_not_pass_as_valid_preview() -> None:
    page = MapsPage(MagicMock())
    page.NETWORK_TIMEOUT = 0
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    page._visible = MagicMock()
    page._visible.return_value.get_attribute.return_value = "Directions Not Available"
    with pytest.raises(TimeoutException):
        page.route_summary()


def test_cleanup_allows_late_prompts_and_waits_for_home_after_transition() -> None:
    page = MapsPage(MagicMock())
    page._get_wait = MagicMock(return_value=WebDriverWait(page.driver, 2, 0.001))
    page.dismiss_known_onboarding = MagicMock(side_effect=[True] * 7 + [False] * 3)
    close = MagicMock()
    close.click.side_effect = StaleElementReferenceException()
    # A stale card, no visible controls while animating, then both home controls.
    page._visible = MagicMock(
        side_effect=[close, None, None, None, None, None, MagicMock(), MagicMock()]
    )
    page.close_to_home()
    close.click.assert_called_once()
    assert page.dismiss_known_onboarding.call_count == 10


def test_cleanup_requires_home_and_search() -> None:
    page = MapsPage(MagicMock())
    page.NETWORK_TIMEOUT = 0
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    page._visible = MagicMock(side_effect=[None, None, MagicMock(), None])
    with pytest.raises(TimeoutException, match="did not reach home"):
        page.close_to_home()


def test_cleanup_has_bounded_attempts() -> None:
    page = MapsPage(MagicMock())
    page.dismiss_known_onboarding = MagicMock(return_value=False)
    close = MagicMock()
    page._visible = MagicMock(return_value=close)
    page._get_wait = MagicMock(return_value=WebDriverWait(page.driver, 2, 0.001))
    with pytest.raises(AssertionError, match="six"):
        page.close_to_home()
    assert close.click.call_count == 6


@pytest.mark.parametrize("device_name", [None, "iPhone 17 Pro", "Custom Simulator"])
@pytest.mark.parametrize("permission", ["deny", "allow"])
def test_maps_uses_apple_park_on_selected_simulator(
    device_name: str | None, permission: str
) -> None:
    request, driver, launcher = MagicMock(), MagicMock(), MagicMock()
    request.config.getoption.return_value = device_name
    request.param = permission
    request.getfixturevalue.side_effect = [driver, launcher]
    driver.capabilities = {"udid": "selected-simulator"}
    with (
        patch("uiautomation.utils.simulator_control.subprocess.run") as run,
        patch("uiautomation.plugins.fixtures.maps.MapsPage") as page_type,
        patch.object(pytest_plugin, "answer_system_prompt", return_value=True) as answer,
    ):
        fixture = pytest_plugin.maps_home.__wrapped__(request, True)
        assert next(fixture) is page_type.return_value
        page_type.assert_called_once_with(driver)
        page_type.return_value.wait_until_ready.assert_called_once_with(permission)
        for finalizer in reversed(request.addfinalizer.call_args_list):
            finalizer.args[0]()
        answer.assert_called_once_with(driver, "Maps", "deny")
        page_type.return_value.dismiss_known_onboarding.assert_not_called()
    assert [invocation.args[0] for invocation in run.call_args_list] == [
        [
            "xcrun",
            "simctl",
            "privacy",
            "selected-simulator",
            "reset",
            "location",
            "com.apple.Maps",
        ],
        ["xcrun", "simctl", "location", "selected-simulator", "set", "37.3349,-122.00902"],
        [
            "xcrun",
            "simctl",
            "privacy",
            "selected-simulator",
            "reset",
            "location",
            "com.apple.Maps",
        ],
        ["xcrun", "simctl", "location", "selected-simulator", "clear"],
    ]


def test_maps_skips_physical_device_before_driver_setup() -> None:
    request = MagicMock()
    with pytest.raises(pytest.skip.Exception):
        next(pytest_plugin.maps_home.__wrapped__(request, False))
    request.getfixturevalue.assert_not_called()


def test_permission_cleanup_registered_before_launch_failure() -> None:
    request, driver, launcher = MagicMock(), MagicMock(), MagicMock()
    request.getfixturevalue.side_effect = [driver, launcher]
    driver.capabilities = {"udid": "test-simulator"}
    launcher.launch.side_effect = RuntimeError("launch failed")
    with patch("uiautomation.utils.simulator_control.subprocess.run") as run:
        with pytest.raises(RuntimeError, match="launch failed"):
            next(pytest_plugin.maps_home.__wrapped__(request, True))
        for finalizer in reversed(request.addfinalizer.call_args_list):
            finalizer.args[0]()
    assert [call.args[0] for call in run.call_args_list] == [
        ["xcrun", "simctl", "privacy", "test-simulator", "reset", "location", "com.apple.Maps"],
        ["xcrun", "simctl", "location", "test-simulator", "set", "37.3349,-122.00902"],
        ["xcrun", "simctl", "privacy", "test-simulator", "reset", "location", "com.apple.Maps"],
        ["xcrun", "simctl", "location", "test-simulator", "clear"],
    ]
    assert launcher.terminate.call_count == 2


def test_location_cleanup_registered_before_set_failure() -> None:
    request, driver, launcher = MagicMock(), MagicMock(), MagicMock()
    request.getfixturevalue.side_effect = [driver, launcher]
    driver.capabilities = {"udid": "test-simulator"}
    with patch("uiautomation.utils.simulator_control.subprocess.run") as run:
        run.side_effect = [None, RuntimeError("set failed"), None, None]
        with pytest.raises(RuntimeError, match="set failed"):
            next(pytest_plugin.maps_home.__wrapped__(request, True))
        for finalizer in reversed(request.addfinalizer.call_args_list):
            finalizer.args[0]()
    assert run.call_args_list[-1].args[0] == [
        "xcrun",
        "simctl",
        "location",
        "test-simulator",
        "clear",
    ]


@pytest.mark.parametrize("opt_in,is_simulator", [(False, True), (True, False)])
def test_navigation_skips_before_driver_setup(opt_in: bool, is_simulator: bool) -> None:
    request = MagicMock()
    request.config.getoption.return_value = opt_in
    with pytest.raises(pytest.skip.Exception):
        pytest_plugin.maps_navigation_guard.__wrapped__(request, is_simulator)
    request.getfixturevalue.assert_not_called()


def test_navigation_requires_explicit_device() -> None:
    request = MagicMock()
    request.config.getoption.side_effect = lambda option: (
        True if option == "--run-maps-navigation" else None
    )
    with pytest.raises(pytest.UsageError, match="--device-name"):
        pytest_plugin.maps_navigation_guard.__wrapped__(request, True)


def test_navigation_cleanup_registered_before_recenter_fails() -> None:
    request, page = MagicMock(), MagicMock()
    page.recenter_at_apple_park.side_effect = RuntimeError("recenter failed")
    with pytest.raises(RuntimeError, match="recenter failed"):
        pytest_plugin.apple_park_maps.__wrapped__(request, None, page)
    for finalizer in reversed(request.addfinalizer.call_args_list):
        finalizer.args[0]()
    page.end_navigation.assert_called_once()


def test_maps_turns_off_idle_waits_and_restores_them_last() -> None:
    """Maps keeps animating; idle checks stay off until after every cleanup tap."""
    request, driver, launcher = MagicMock(), MagicMock(), MagicMock()
    request.getfixturevalue.side_effect = [driver, launcher]
    driver.capabilities = {"udid": "test-simulator"}
    driver.get_settings.return_value = {"waitForIdleTimeout": 7.5}
    request.param = "deny"
    with (
        patch("uiautomation.utils.simulator_control.subprocess.run"),
        patch.object(pytest_plugin.MapsPage, "wait_until_ready"),
        patch.object(pytest_plugin.MapsPage, "close_to_home") as close_to_home,
    ):
        next(pytest_plugin.maps_home.__wrapped__(request, True))
        assert driver.update_settings.call_args_list == [call({"waitForIdleTimeout": 0.0})]
        for finalizer in reversed(request.addfinalizer.call_args_list):
            finalizer.args[0]()
    close_to_home.assert_called_once()
    # The restore was registered first, so it runs after close_to_home and the resets.
    assert driver.update_settings.call_args_list[-1] == call({"waitForIdleTimeout": 7.5})


def test_idle_wait_is_restored_when_maps_fails_to_launch() -> None:
    request, driver, launcher = MagicMock(), MagicMock(), MagicMock()
    request.getfixturevalue.side_effect = [driver, launcher]
    driver.capabilities = {"udid": "test-simulator"}
    driver.get_settings.return_value = {}
    launcher.launch.side_effect = RuntimeError("launch failed")
    with patch("uiautomation.utils.simulator_control.subprocess.run"):
        with pytest.raises(RuntimeError):
            next(pytest_plugin.maps_home.__wrapped__(request, True))
        for finalizer in reversed(request.addfinalizer.call_args_list):
            finalizer.args[0]()
    assert driver.update_settings.call_args_list[-1] == call(
        {"waitForIdleTimeout": pytest_plugin.DEFAULT_IDLE_TIMEOUT}
    )


def _stuck_eta_sheet(page: MapsPage, open_calls: int) -> dict[str, MagicMock]:
    """Show the ETA sheet for ``open_calls`` lookups of its heading, then close it."""
    controls = {name: MagicMock(name=name) for name in ("Not Now", "Enable Notifications")}
    controls["Not Now"].rect = {"x": 38, "y": 784, "width": 326, "height": 52}
    remaining = {"heading": open_calls}

    def visible(locator):
        name = locator[1]
        if name == "Get Notified When Friends Share Their ETAs":
            remaining["heading"] -= 1
            return MagicMock() if remaining["heading"] >= 0 else None
        return controls.get(name)

    page._visible = MagicMock(side_effect=visible)
    return controls


def test_cleanup_resumes_maps_once_and_requires_real_home_controls() -> None:
    page = MapsPage(MagicMock())
    page._get_wait = MagicMock(return_value=WebDriverWait(page.driver, 2, 0.001))
    page._sheet_attempts[ETA_SHEET] = len(STUCK_SHEET_STEPS)
    screen = {ETA_SHEET: MagicMock()}

    def resume(bundle_id: str) -> None:
        assert bundle_id == SystemApps.MAPS.value
        screen.clear()
        screen.update({page.HOME[1]: MagicMock(), page.SEARCH[1]: MagicMock()})

    page._visible = MagicMock(side_effect=lambda locator: screen.get(locator[1]))
    page.driver.activate_app.side_effect = resume
    with patch("uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False):
        page.close_to_home()
    page.driver.execute_script.assert_called_once_with("mobile: pressButton", {"name": "home"})
    page.driver.activate_app.assert_called_once_with(SystemApps.MAPS.value)
    page.driver.terminate_app.assert_not_called()


@pytest.mark.parametrize("permission", ["deny", "allow"])
def test_eta_sheet_before_search_resumes_and_rechecks_the_search_field(permission: str) -> None:
    page = MapsPage(MagicMock())
    page._get_wait = MagicMock(return_value=WebDriverWait(page.driver, 1, 0.001))
    page._sheet_attempts[ETA_SHEET] = len(STUCK_SHEET_STEPS)
    screen = {ETA_SHEET: MagicMock()}
    field = MagicMock()

    def resume(bundle: str) -> None:
        assert bundle == SystemApps.MAPS.value
        screen.clear()
        screen[page.SEARCH[1]] = field

    page._visible = MagicMock(side_effect=lambda locator: screen.get(locator[1]))
    page.driver.activate_app.side_effect = resume
    with patch(
        "uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False
    ) as answer:
        assert page.ready_control(page.SEARCH, permission) is field
    page.driver.execute_script.assert_called_once_with("mobile: pressButton", {"name": "home"})
    assert answer.call_args_list == [call(page.driver, "Maps", permission)] * 3
    assert ETA_SHEET not in page._sheet_attempts


def test_unknown_alert_behind_eta_fails_and_returns_to_maps() -> None:
    page = MapsPage(MagicMock())
    page._sheet_attempts[ETA_SHEET] = len(STUCK_SHEET_STEPS)
    _stuck_eta_sheet(page, open_calls=1)
    with (
        patch(
            "uiautomation.pages.maps.maps_page.answer_system_prompt",
            side_effect=[False, AssertionError("Unexpected Maps alert")],
        ),
        pytest.raises(AssertionError, match="Unexpected Maps alert"),
    ):
        page.wait_until_ready()
    page.driver.activate_app.assert_called_once_with(SystemApps.MAPS.value)


def test_persistent_eta_sheet_fails_after_one_resume() -> None:
    page = MapsPage(MagicMock())
    page._get_wait = MagicMock(return_value=WebDriverWait(page.driver, 2, 0.001))
    _stuck_eta_sheet(page, open_calls=100)
    with (
        patch("uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False),
        pytest.raises(AssertionError, match="stayed open"),
    ):
        page.close_to_home()
    page.driver.activate_app.assert_called_once_with(SystemApps.MAPS.value)


def test_stuck_eta_sheet_escalates_through_other_ways_out(caplog) -> None:
    page = MapsPage(MagicMock())
    with patch("uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False):
        controls = _stuck_eta_sheet(page, open_calls=7)
        for _ in range(7):
            assert page.dismiss_known_onboarding()
        # Its own button twice, then a swipe, a tap by position, and Enable Notifications.
        assert controls["Not Now"].click.call_count == 2
        assert page.driver.execute_script.call_args_list == [
            call("mobile: swipe", {"direction": "down"}),
            call("mobile: tap", {"x": 201.0, "y": 810.0}),
        ]
        controls["Enable Notifications"].click.assert_called_once()
        # The sheet closes on the next call; the step that worked is reported.
        assert not page.dismiss_known_onboarding()
    assert "closed after: Enable Notifications, then decline" in caplog.text


def test_sheet_that_closes_after_one_tap_never_escalates(caplog) -> None:
    page = MapsPage(MagicMock())
    with patch("uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False):
        controls = _stuck_eta_sheet(page, open_calls=1)
        assert page.dismiss_known_onboarding()
        assert not page.dismiss_known_onboarding()
    controls["Not Now"].click.assert_called_once()
    page.driver.execute_script.assert_not_called()
    assert caplog.text == ""


def test_sheet_that_never_closes_fails_with_what_was_tried() -> None:
    page = MapsPage(MagicMock())
    page._resumed_for_eta = True
    with patch("uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False):
        _stuck_eta_sheet(page, open_calls=100)
        for _ in range(9):
            assert page.dismiss_known_onboarding()
        with pytest.raises(AssertionError, match="stayed open after 9 attempts: tap its button"):
            page.dismiss_known_onboarding()


def test_route_options_tip_waits_instead_of_tapping_enable_notifications() -> None:
    page = MapsPage(MagicMock())
    close = MagicMock()
    enable = MagicMock()
    page._visible = MagicMock(
        side_effect=lambda locator: {
            "Choose Your Route Options": MagicMock(),
            "xmark.circle.fill": close,
            "Enable Notifications": enable,
        }.get(locator[1])
    )
    with patch("uiautomation.pages.maps.maps_page.answer_system_prompt", return_value=False):
        for _ in range(9):
            assert page.dismiss_known_onboarding()
    enable.click.assert_not_called()
    assert close.click.call_count == 2


def test_readiness_checks_both_controls_after_prompts_clear() -> None:
    page = MapsPage(MagicMock())
    page.dismiss_known_onboarding = MagicMock(side_effect=[True, False])
    page._visible = MagicMock(return_value=MagicMock())
    page.wait_until_ready("allow")
    assert page.dismiss_known_onboarding.call_args_list == [call("allow"), call("allow")]
    assert page._visible.call_args_list == [call(page.HOME), call(page.SEARCH)]
