"""Command-line options and test selection policy."""

import pytest

from uiautomation.utils.selection import APPS, apps_of_test
from uiautomation.utils.simulator_control import (
    APPEARANCES,
    CONTENT_SIZES,
)


def pytest_addoption(parser):
    """Add custom command line options."""
    parser.addoption(
        "--run-integration", action="store_true", help="Enable tests using an iOS device"
    )
    parser.addoption(
        "--app",
        action="append",
        choices=APPS,
        default=[],
        help="Only this app's tests (repeatable)",
    )
    parser.addoption(
        "--run-diagnostics", action="store_true", help="Include environment-dependent diagnostics"
    )
    parser.addoption(
        "--run-lifecycle",
        action="store_true",
        help="Enable owned-data lifecycle tests on an explicitly named simulator",
    )
    parser.addoption(
        "--run-maps-navigation",
        action="store_true",
        help="Enable Maps navigation from the Apple Park location used by all Maps tests",
    )
    parser.addoption(
        "--restart-simulator",
        action="store_true",
        help="Restart simulator for stuck-runtime recovery",
    )
    parser.addoption(
        "--headless-simulator", action="store_true", help="Boot without opening Device Hub"
    )
    parser.addoption(
        "--appearance",
        choices=APPEARANCES,
        help="Run with this simulator appearance; the original is restored afterwards",
    )
    parser.addoption(
        "--content-size",
        choices=CONTENT_SIZES,
        help="Run with this Dynamic Type size; the original is restored afterwards",
    )
    parser.addoption(
        "--artifacts-dir", default="artifacts", help="Root directory for run artifacts"
    )
    parser.addoption(
        "--device-name",
        action="store",
        default=None,
        help="iOS device name (default: best available simulator)",
    )
    parser.addoption(
        "--platform-version",
        action="store",
        default=None,
        help="iOS platform version (default: latest matching simulator runtime)",
    )
    parser.addoption(
        "--appium-server",
        action="store",
        default="http://localhost:4723",
        help="Appium server URL (default: http://localhost:4723)",
    )
    parser.addoption(
        "--no-reset",
        action="store_true",
        default=False,
        help="Preserve app/device state between driver sessions",
    )
    parser.addoption(
        "--skip-simulator-state-reset",
        action="store_true",
        default=False,
        help="Skip simulator app termination and privacy reset before session start",
    )
    # Physical device options
    parser.addoption(
        "--udid",
        action="store",
        default=None,
        help="Device UDID for physical device testing (omit for simulator)",
    )
    parser.addoption(
        "--team-id",
        action="store",
        default=None,
        help="Apple Developer Team ID for code signing (required for physical devices)",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Classify tests and exclude device work unless explicitly enabled."""
    selected, deselected = [], []
    apps = set(config.getoption("--app"))
    for item in items:
        if "integration" in item.path.parts or "scripts" in item.path.parts:
            item.add_marker(pytest.mark.integration)
        elif "unit" in item.path.parts:
            item.add_marker(pytest.mark.unit)
        required = item.get_closest_marker("real_device")
        if required is not None and config.getoption("--udid") is None:
            reason = required.kwargs.get("reason", "Requires a physical iOS device")
            item.add_marker(pytest.mark.skip(reason=reason))
        if (
            item.get_closest_marker("integration") and not config.getoption("--run-integration")
        ) or (item.get_closest_marker("diagnostic") and not config.getoption("--run-diagnostics")):
            deselected.append(item)
        elif apps and not apps & apps_of_test(item.path, getattr(item, "originalname", item.name)):
            deselected.append(item)
        else:
            selected.append(item)
    items[:] = selected
    config.hook.pytest_deselected(items=deselected)
