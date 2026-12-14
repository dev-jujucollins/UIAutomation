"""Failure evidence, run metadata and timeout handling."""

import base64
import logging
from pathlib import Path
from time import time

import pytest

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.utils.failure_artifacts import TestTimeout, artifact_links, capture_failure
from uiautomation.utils.html_report import MAX_EMBEDDED_SCREENSHOT_BYTES

from .state import (
    ACTIVE_DRIVER,
    RUN_DIRECTORY,
    RUN_REPORT,
    SESSION_START_BUDGET_SECONDS,
    SESSION_STARTING,
    TEST_STARTED,
    _starts_session,
)
from .timing import record_operations

OPERATIONS = pytest.StashKey[dict[str, float]]()


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    """Remember completed driver fixtures even if a dependent fixture fails."""
    outcome = yield
    if fixturedef.argname == "driver" and outcome.excinfo is None:
        driver = outcome.get_result()
        request.node.stash[ACTIVE_DRIVER] = driver
        capabilities = getattr(driver, "capabilities", None)
        if isinstance(capabilities, dict):
            request.config.stash[RUN_REPORT].set_capabilities(capabilities)
    if fixturedef.argname == "driver_config" and outcome.excinfo is None:
        target = outcome.get_result()
        request.config.stash[RUN_REPORT].set_target(target.device_name, target.platform_version)


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids: list[str]) -> None:
    """Keep controller selection metadata when workers own collection."""
    node.config.stash[RUN_REPORT].record_selection(ids)


def _crash_bundle(item: pytest.Item) -> str | None:
    """
    Choose the app whose simulator crash reports belong with a failing test.

    Args:
        item: The failing test item.

    Returns:
        Bundle identifier of the app the test's markers select, or None.
    """
    for marker in item.iter_markers():
        app = SystemApps.__members__.get(marker.name.upper())
        if app is not None:
            return app.value
    return None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Bound crash evidence to this test, including fixture setup."""
    item.stash[TEST_STARTED] = time()


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """
    Capture screenshot on test failure.
    """
    outcome = yield
    report = outcome.get_result()

    # pytest and xdist preserve custom report attributes. Keep the setup and
    # teardown buckets separate, including fixtures requested lazily during a call.
    operations = item.stash.get(OPERATIONS, {})
    if operations:
        report.operation_seconds = {k: round(v, 6) for k, v in operations.items()}
        operations.clear()
    # Only send fixed descriptions and exception types, never arbitrary skip or error text.
    if report.skipped:
        if item.get_closest_marker("real_device") and not item.config.getoption("--udid"):
            report.result_note = "Requires a physical iOS device."
        elif item.get_closest_marker("lifecycle") and not item.config.getoption("--run-lifecycle"):
            report.result_note = "Requires --lifecycle on a named simulator."
        elif item.get_closest_marker("maps_navigation") and not item.config.getoption(
            "--run-maps-navigation"
        ):
            report.result_note = "Requires --maps-navigation on a named simulator."
    if report.failed:
        if call.excinfo:
            report.result_note = call.excinfo.typename
        driver = item.funcargs.get("driver", item.stash.get(ACTIVE_DRIVER, None))
        driver_config = item.funcargs.get("driver_config")
        log_path = (
            Path(driver_config.appium_log_path)
            if driver_config is not None
            else item.config.stash[RUN_DIRECTORY] / "appium.log"
        )
        try:
            crash_context = None
            capabilities = getattr(driver, "capabilities", {})
            udid = (
                capabilities.get("udid", capabilities.get("appium:udid"))
                if isinstance(capabilities, dict)
                else None
            )
            udid = udid or getattr(driver_config, "udid", None)
            bundle = _crash_bundle(item)
            if isinstance(udid, str) and bundle and not item.config.getoption("--udid"):
                crash_context = (udid, bundle, item.stash.get(TEST_STARTED, call.start))
            destination = capture_failure(
                item.config.stash[RUN_DIRECTORY],
                item.nodeid,
                report.when,
                driver,
                log_path,
                str(report.longrepr),
                simulator_crash=crash_context,
            )
            report.sections.append(("Failure artifacts", str(destination)))
            report.user_properties.append(("failure_artifacts", str(destination)))
            html_path = item.config.getoption("htmlpath", default=None)
            if html_path and item.config.pluginmanager.hasplugin("html"):
                from pytest_html import extras

                screen = destination / "screen.png"
                # Base64 is embedded in self-contained reports and saved as an asset
                # otherwise; oversized screenshots stay as links to keep emails small.
                screenshot = (
                    [extras.png(base64.b64encode(screen.read_bytes()).decode(), name="Screen")]
                    if screen.is_file() and screen.stat().st_size <= MAX_EMBEDDED_SCREENSHOT_BYTES
                    else []
                )
                report.extras = (
                    getattr(report, "extras", [])
                    + screenshot
                    + [
                        extras.url(url, name=name)
                        for name, url in artifact_links(destination, Path(html_path).resolve())
                    ]
                )
        except (Exception, TestTimeout):
            # TestTimeout too: a test timeout here would otherwise abort the whole run.
            logging.getLogger(__name__).exception("Unable to save failure artifacts")


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None):
    """Give the test that starts the shared session extra time, before pytest-timeout reads it."""
    if (
        _starts_session(item)
        and not item.config.stash.get(SESSION_STARTING, False)
        and item.config.pluginmanager.hasplugin("timeout")
    ):
        marker = item.get_closest_marker("timeout")
        base = marker.args[0] if marker and marker.args else item.config.getoption("timeout")
        if base is None:
            base = item.config.getini("timeout")
        if base and float(base) > 0:
            item.add_marker(
                pytest.mark.timeout(float(base) + SESSION_START_BUDGET_SECONDS), append=False
            )
    with record_operations() as operations:
        item.stash[OPERATIONS] = operations
        return (yield)


def pytest_terminal_summary(terminalreporter) -> None:
    """List each failure's evidence after the run, instead of only inside its traceback."""
    rows = [
        (report.nodeid, report.when, Path(value))
        for key in ("failed", "error")
        for report in terminalreporter.stats.get(key, [])
        for name, value in getattr(report, "user_properties", [])
        if name == "failure_artifacts"
    ]
    if not rows:
        return
    terminalreporter.section("Failure artifacts")
    for nodeid, phase, folder in rows:
        terminalreporter.write_line(f"{nodeid} ({phase})")
        for file in ("screen.png", "page.xml", "failure.json"):
            if (folder / file).is_file():
                terminalreporter.write_line(f"  {file:<12} {folder / file}")
