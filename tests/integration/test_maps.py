"""Maps journeys on the selected simulator, including Apple Park guidance."""

import pytest

from uiautomation.pages.maps import MapsPage

pytestmark = pytest.mark.maps
ORIGIN = "Palace of Fine Arts"
DESTINATION = "Golden Gate Bridge"
CITY = "San Francisco"


@pytest.mark.smoke
@pytest.mark.parametrize("maps_home", ["deny", "allow"], indirect=True)
def test_launch_and_search_with_location_permission(maps_home: MapsPage) -> None:
    """Both location decisions permit manual place search and dismissal."""
    maps_home.search_place("Golden Gate Bridge San Francisco", "Golden Gate Bridge")
    maps_home.close_to_home()


@pytest.mark.parametrize("query", ["Golden Gate Bridge", "1 Ferry Building San Francisco"])
def test_edit_clear_and_cancel_search(maps_home: MapsPage, query: str) -> None:
    """Search input can be replaced, cleared, and canceled without a result selection."""
    maps_home.edit_search(query)
    assert maps_home.query() == query
    maps_home.edit_search("Palace of Fine Arts")
    assert maps_home.query() == "Palace of Fine Arts"
    maps_home.edit_search("")
    assert maps_home.query() == ""
    maps_home.close_to_home()


def _plan_drive(maps: MapsPage) -> str:
    """Plan a real route through the place card with location access denied."""
    maps.search_place(f"{DESTINATION} {CITY}", DESTINATION)
    maps.open_directions()
    maps.choose_waypoint("Choose an origin", ORIGIN, CITY)
    driving = maps.select_mode("drive")
    maps.require_waypoints(ORIGIN, DESTINATION)
    return driving


@pytest.mark.journey
def test_place_directions_round_trip(maps_home: MapsPage, request: pytest.FixtureRequest) -> None:
    """Verify driving instructions to the bridge and back to the Palace."""
    outbound = _plan_drive(maps_home)
    maps_home.choose_waypoint("Add Stop", ORIGIN, CITY)
    round_trip = maps_home.select_mode("drive", previous=outbound)
    stops = (ORIGIN, DESTINATION, ORIGIN)
    maps_home.require_waypoints(*stops)
    assert "1 stop" in round_trip.split(", "), round_trip
    request.addfinalizer(maps_home.end_navigation)
    maps_home.open_steps(ORIGIN)
    maps_home.require_step_details(*stops)


@pytest.mark.journey
def test_route_preview_and_travel_modes(maps_home: MapsPage) -> None:
    """Drive, walk, and drive again with fresh metrics for the same two places."""
    driving = _plan_drive(maps_home)
    walking = maps_home.select_mode("walk", previous=driving)
    maps_home.require_waypoints(ORIGIN, DESTINATION)
    maps_home.select_mode("drive", previous=walking)
    maps_home.require_waypoints(ORIGIN, DESTINATION)
    maps_home.close_to_home()


@pytest.mark.journey
def test_search_repeatability(maps_home: MapsPage) -> None:
    """Two complete search/dismiss cycles leave no blocking route or place card."""
    for _ in range(2):
        maps_home.search_place("Golden Gate Bridge San Francisco", "Golden Gate Bridge")
        maps_home.close_to_home()


@pytest.mark.maps_navigation
@pytest.mark.journey
@pytest.mark.parametrize("maps_home", ["allow"], indirect=True)
def test_directions_from_apple_park_location(apple_park_maps: MapsPage) -> None:
    """Start driving guidance from simulated Apple Park to Golden Gate Bridge."""
    apple_park_maps.search_place("Golden Gate Bridge San Francisco", "Golden Gate Bridge")
    apple_park_maps.open_directions()
    assert apple_park_maps.waypoints() == ["My Location", "Golden Gate Bridge"]
    assert apple_park_maps.valid_summary(apple_park_maps.route_summary())
    assert apple_park_maps.open_steps("Golden Gate Bridge")
