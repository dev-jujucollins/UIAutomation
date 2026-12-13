"""Tests for ios driver."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from uiautomation.drivers.ios_driver import IOSDriver, IOSDriverConfig
from uiautomation.utils.simulator_control import (
    SimulatorDevice,
)


@pytest.fixture(autouse=True)
def stop_wda():
    """Never signal real WebDriverAgent processes from unit tests."""
    with (
        patch("uiautomation.drivers.ios_driver.stop_stray_wda") as by_device,
        patch("uiautomation.drivers.ios_driver.stop_wda_using") as by_folder,
    ):
        yield by_device, by_folder


@pytest.mark.parametrize("auto_boot", [True, False])
def test_default_driver_resolves_latest_simulator_at_start(auto_boot: bool) -> None:
    devices = [
        SimulatorDevice("iPhone 18 Pro", "old", "27.2", "Booted", True),
        SimulatorDevice("iPhone 18 Pro", "new", "27.3", "Shutdown", True),
    ]
    with (
        patch(
            "uiautomation.utils.simulator_control.list_available_simulators", return_value=devices
        ) as inventory,
        patch("uiautomation.drivers.ios_driver.boot_simulator") as boot,
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state"),
        patch("uiautomation.drivers.ios_driver.open_simulator_app"),
    ):
        wrapper = IOSDriver(IOSDriverConfig(auto_boot_simulator=auto_boot))
        inventory.assert_not_called()
        wrapper._prepare_simulator()
        capabilities = wrapper._build_options().to_capabilities()
    assert capabilities["appium:deviceName"] == "iPhone 18 Pro"
    assert capabilities["appium:platformVersion"] == "27.3"
    if auto_boot:
        boot.assert_called_once_with("new")
    else:
        boot.assert_not_called()


@pytest.mark.parametrize("auto_boot", [True, False])
def test_remote_simulator_rejected_before_any_setup(auto_boot: bool) -> None:
    wrapper = IOSDriver(
        IOSDriverConfig(appium_server_url="http://ci-host:4723", auto_boot_simulator=auto_boot)
    )
    with (
        patch.object(wrapper, "_prepare_simulator") as prepare,
        patch.object(wrapper, "_ensure_appium_server") as server,
        pytest.raises(RuntimeError, match="require local Appium"),
    ):
        wrapper.start()
    prepare.assert_not_called()
    server.assert_not_called()
    assert wrapper.config.udid is None


def test_remote_physical_device_skips_simulator_lookup() -> None:
    server = "http://ci-host:4723"
    wrapper = IOSDriver(IOSDriverConfig(appium_server_url=server, udid="phone"))
    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator") as find,
        patch("uiautomation.drivers.ios_driver.is_appium_server_running", return_value=True),
        patch("uiautomation.drivers.ios_driver.webdriver.webdriver.WebDriver") as connect,
    ):
        wrapper.start()
        wrapper.quit()
    find.assert_not_called()
    assert connect.call_args.kwargs["command_executor"] == server
    assert connect.call_args.kwargs["options"].to_capabilities()["appium:udid"] == "phone"


def test_ios_driver_prepares_simulator_and_local_appium() -> None:
    """Driver should boot simulator and start local Appium when missing."""
    config = IOSDriverConfig(
        device_name="iPhone 17 Pro",
        platform_version="26.4",
        appium_log_path=str(Path("artifacts") / "test-appium.log"),
    )
    driver = IOSDriver(config=config)
    service = MagicMock()
    webdriver_instance = MagicMock()
    simulator = SimulatorDevice("iPhone 17 Pro", "sim-udid", "26.4", "Shutdown", True)

    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.boot_simulator") as boot_simulator,
        patch("uiautomation.drivers.ios_driver.shutdown_simulator") as shutdown_simulator,
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state") as reset_simulator_state,
        patch("uiautomation.drivers.ios_driver.open_simulator_app") as open_simulator_app,
        patch("uiautomation.drivers.ios_driver.is_appium_server_running", return_value=False),
        patch("uiautomation.drivers.ios_driver.start_appium_service", return_value=service),
        patch(
            "uiautomation.drivers.ios_driver.webdriver.webdriver.WebDriver",
            return_value=webdriver_instance,
        ),
    ):
        driver.start()

    assert config.udid == "sim-udid"
    boot_simulator.assert_called_once_with("sim-udid")
    shutdown_simulator.assert_not_called()
    reset_simulator_state.assert_called_once_with("sim-udid")
    open_simulator_app.assert_called_once_with("sim-udid")
    # Headless mode would make Appium quit Device Hub and reboot the simulator.
    assert driver._build_options().to_capabilities()["appium:isHeadless"] is False
    service.stop.assert_not_called()
    driver.quit()
    service.stop.assert_called_once_with()


def test_headless_simulator_skips_device_hub() -> None:
    driver = IOSDriver(IOSDriverConfig(open_simulator_app=False))
    simulator = SimulatorDevice("iPhone 17 Pro", "sim-udid", "26.4", "Booted", True)
    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.boot_simulator"),
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state"),
        patch("uiautomation.drivers.ios_driver.open_simulator_app") as open_window,
    ):
        driver._prepare_simulator()
    open_window.assert_not_called()
    assert driver._build_options().to_capabilities()["appium:isHeadless"] is True


def test_ios_driver_can_skip_simulator_state_reset() -> None:
    """Driver should preserve simulator state when reset is disabled."""
    config = IOSDriverConfig(
        device_name="iPhone 17 Pro",
        platform_version="26.4",
        reset_simulator_state=False,
    )
    driver = IOSDriver(config=config)
    simulator = SimulatorDevice("iPhone 17 Pro", "sim-udid", "26.4", "Shutdown", True)

    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.boot_simulator"),
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state") as reset_simulator_state,
        patch("uiautomation.drivers.ios_driver.open_simulator_app"),
        patch("uiautomation.drivers.ios_driver.is_appium_server_running", return_value=True),
        patch(
            "uiautomation.drivers.ios_driver.webdriver.webdriver.WebDriver",
            return_value=MagicMock(),
        ),
    ):
        driver.start()

    reset_simulator_state.assert_not_called()


def test_ios_driver_restarts_booted_simulator_when_requested() -> None:
    """Fresh simulator sessions should not inherit a stuck booted runtime."""
    config = IOSDriverConfig(
        device_name="iPhone 17 Pro", platform_version="26.4", restart_simulator=True
    )
    driver = IOSDriver(config=config)
    simulator = SimulatorDevice("iPhone 17 Pro", "sim-udid", "26.4", "Booted", True)

    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.shutdown_simulator") as shutdown_simulator,
        patch("uiautomation.drivers.ios_driver.boot_simulator") as boot_simulator,
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state"),
        patch("uiautomation.drivers.ios_driver.open_simulator_app"),
        patch("uiautomation.drivers.ios_driver.is_appium_server_running", return_value=True),
        patch(
            "uiautomation.drivers.ios_driver.webdriver.webdriver.WebDriver",
            return_value=MagicMock(),
        ),
    ):
        driver.start()

    shutdown_simulator.assert_called_once_with("sim-udid")
    boot_simulator.assert_called_once_with("sim-udid")


def test_ios_driver_wraps_session_start_errors_with_appium_log(tmp_path: Path) -> None:
    """Session start failures should include recent Appium diagnostics."""
    log_path = tmp_path / "appium.log"
    log_path.write_text("old\nWebDriverAgent failed\n", encoding="utf-8")
    config = IOSDriverConfig(
        device_name="iPhone 17 Pro",
        platform_version="26.4",
        appium_log_path=str(log_path),
        reset_simulator_state=False,
    )
    driver = IOSDriver(config=config)
    simulator = SimulatorDevice("iPhone 17 Pro", "sim-udid", "26.4", "Shutdown", True)

    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.boot_simulator"),
        patch("uiautomation.drivers.ios_driver.open_simulator_app"),
        patch("uiautomation.drivers.ios_driver.is_appium_server_running", return_value=True),
        patch(
            "uiautomation.drivers.ios_driver.webdriver.webdriver.WebDriver",
            side_effect=ConnectionError("closed"),
        ),
    ):
        try:
            driver.start()
        except RuntimeError as error:
            assert "Failed to start iOS Appium session" in str(error)
            assert "WebDriverAgent failed" in str(error)
        else:
            raise AssertionError("Expected RuntimeError")


def test_existing_server_needs_no_local_appium_installation() -> None:
    wrapper = IOSDriver()
    with (
        patch("uiautomation.drivers.ios_driver.is_appium_server_running", return_value=True),
        patch(
            "uiautomation.utils.appium_service.which",
            side_effect=AssertionError("unneeded CLI lookup"),
        ),
    ):
        wrapper._ensure_appium_server()


def test_startup_preserves_original_error_when_logs_and_cleanup_fail(tmp_path: Path) -> None:
    wrapper = IOSDriver(IOSDriverConfig(appium_log_path=str(tmp_path)))
    original = ConnectionError("device disconnected")
    wrapper._prepare_simulator = MagicMock()
    wrapper._ensure_appium_server = MagicMock()
    wrapper.quit = MagicMock(side_effect=RuntimeError("cleanup failed"))
    with patch(
        "uiautomation.drivers.ios_driver.webdriver.webdriver.WebDriver", side_effect=original
    ):
        with pytest.raises(RuntimeError, match="Failed to start") as caught:
            wrapper.start()
    assert caught.value.__cause__ is original
    wrapper.quit.assert_called_once()


def test_build_options_failure_still_cleans_up() -> None:
    wrapper = IOSDriver()
    wrapper._prepare_simulator = MagicMock()
    wrapper._ensure_appium_server = MagicMock()
    wrapper._build_options = MagicMock(side_effect=ValueError("bad options"))
    wrapper.quit = MagicMock()
    with pytest.raises(RuntimeError, match="Failed to start"):
        wrapper.start()
    wrapper.quit.assert_called_once()


def test_driver_config_defaults_to_resetting_state() -> None:
    """Driver sessions should reset state unless explicitly overridden."""
    config = IOSDriverConfig()
    assert config.no_reset is False


def test_quit_stops_owned_server_when_session_quit_fails() -> None:
    """Broken device connections must not leak an owned Appium process."""
    wrapper = IOSDriver()
    driver, service = MagicMock(), MagicMock()
    wrapper._driver = driver
    wrapper._managed_appium_service = service
    driver.quit.side_effect = RuntimeError("connection lost")
    with pytest.raises(RuntimeError, match="connection lost"):
        wrapper.quit()
    service.stop.assert_called_once()
    wrapper.quit()
    service.stop.assert_called_once()


def test_booted_simulator_is_reused_with_app_state_reset() -> None:
    """Normal startup should reset app state without restarting the runtime."""
    wrapper = IOSDriver(IOSDriverConfig(open_simulator_app=False))
    simulator = SimulatorDevice("iPhone", "sim-id", "26.4", "Booted", True)
    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.shutdown_simulator") as shutdown,
        patch("uiautomation.drivers.ios_driver.boot_simulator") as boot,
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state") as reset,
    ):
        wrapper._prepare_simulator()
    shutdown.assert_not_called()
    boot.assert_called_once_with("sim-id")
    reset.assert_called_once_with("sim-id")


def test_startup_stops_webdriveragent_left_on_any_simulator(stop_wda) -> None:
    """A run left on another simulator holds port 8100; its build folder identifies it."""
    by_device, by_folder = stop_wda
    wrapper = IOSDriver(
        IOSDriverConfig(open_simulator_app=False, derived_data_path="artifacts/wda-derived-data")
    )
    simulator = SimulatorDevice("iPhone", "sim-id", "27.2", "Booted", True)
    with (
        patch("uiautomation.drivers.ios_driver.get_preferred_simulator", return_value=simulator),
        patch("uiautomation.drivers.ios_driver.boot_simulator"),
        patch("uiautomation.drivers.ios_driver.reset_simulator_app_state"),
    ):
        wrapper._prepare_simulator()
    by_device.assert_called_once_with("sim-id")
    by_folder.assert_called_once_with(Path("artifacts/wda-derived-data").resolve())
