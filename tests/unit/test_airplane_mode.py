"""Simulated radio states for the Settings hardware journeys."""

from unittest.mock import MagicMock

import pytest

from tests.integration import test_settings as settings
from uiautomation.pages.settings import SettingsHomePage, WifiSettingsPage


class RadioState:
    """Model a phone with independent Wi-Fi preferences in each mode."""

    def __init__(self, airplane: bool, normal_wifi: bool, airplane_wifi: bool) -> None:
        self.airplane = airplane
        self.wifi = {False: normal_wifi, True: airplane_wifi}
        self.home = True
        self.changes: list[tuple[bool, bool]] = []

    def is_home_visually_ready(self) -> bool:
        return self.home

    def assert_home_visually_ready(self) -> None:
        assert self.home

    def is_airplane_mode_on(self) -> bool:
        assert self.home
        return self.airplane

    def set_airplane_mode(self, enabled: bool) -> None:
        assert self.home
        self.airplane = enabled

    def toggle_airplane_mode(self) -> None:
        self.set_airplane_mode(not self.airplane)

    def go_to_wifi(self) -> "RadioState":
        assert self.home
        self.home = False
        return self

    def is_on_wifi_page(self) -> bool:
        return not self.home

    def go_back_to_settings(self) -> None:
        assert not self.home
        self.home = True

    def is_wifi_enabled(self) -> bool:
        assert not self.home
        return self.wifi[self.airplane]

    def toggle_wifi(self) -> None:
        self.wifi[self.airplane] = not self.is_wifi_enabled()
        self.changes.append((self.airplane, self.wifi[self.airplane]))

    def enable_wifi(self) -> None:
        assert not self.home
        self.wifi[self.airplane] = True

    def disable_wifi(self) -> None:
        assert not self.home
        self.wifi[self.airplane] = False


@pytest.mark.parametrize("airplane", [False, True])
@pytest.mark.parametrize("normal_wifi", [False, True])
@pytest.mark.parametrize("airplane_wifi", [False, True])
def test_radios_return_to_original_state(
    airplane: bool, normal_wifi: bool, airplane_wifi: bool
) -> None:
    phone = RadioState(airplane, normal_wifi, airplane_wifi)
    before = phone.wifi.copy()
    case = settings.TestAirplaneMode()
    case.test_wifi_toggle_in_airplane_mode(phone)
    assert phone.changes == [(True, not airplane_wifi)]
    assert phone.is_airplane_mode_on() is airplane
    assert phone.wifi == before
    case.test_airplane_mode_toggle(phone)
    assert phone.is_airplane_mode_on() is airplane
    assert phone.wifi == before


@pytest.mark.parametrize(
    "failure, error, message",
    [
        ("unchanged", AssertionError, "Wi-Fi did not change"),
        ("airplane_off", AssertionError, "Wi-Fi disabled Airplane Mode"),
        ("after_tap", RuntimeError, "response lost"),
        ("navigation", RuntimeError, "back failed"),
    ],
)
def test_restore_radios_after_wifi_failure(
    failure: str, error: type[Exception], message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = RadioState(False, True, False)
    toggle, back = phone.toggle_wifi, phone.go_back_to_settings

    def change() -> None:
        if failure != "unchanged":
            toggle()
        if failure == "airplane_off":
            phone.airplane = False
        if failure == "after_tap":
            raise RuntimeError("response lost")
        if failure == "navigation":
            monkeypatch.setattr(phone, "go_back_to_settings", interrupted_back)

    # A transient navigation error leaves Wi-Fi open for the cleanup to recover.
    def interrupted_back() -> None:
        monkeypatch.setattr(phone, "go_back_to_settings", back)
        raise RuntimeError("back failed")

    monkeypatch.setattr(phone, "toggle_wifi", change)
    with pytest.raises(error, match=message):
        settings.TestAirplaneMode().test_wifi_toggle_in_airplane_mode(phone)
    assert not phone.is_airplane_mode_on()
    assert phone.wifi == {False: True, True: False}


@pytest.mark.parametrize("value", [None, "", "unknown", "2"])
def test_reading_invalid_radio_state_fails_before_any_tap(value: str | None) -> None:
    driver = MagicMock()
    driver.find_element.return_value.get_attribute.return_value = value
    with pytest.raises(ValueError, match="Invalid Airplane Mode"):
        SettingsHomePage(driver).is_airplane_mode_on()
    with pytest.raises(ValueError, match="Invalid Wi-Fi"):
        WifiSettingsPage(driver).is_wifi_enabled()
    driver.find_element.return_value.click.assert_not_called()
