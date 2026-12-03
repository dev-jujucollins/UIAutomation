"""Pytest options, policy hooks, failure artifacts, and app fixtures for iOS tests."""

import base64
import fcntl
import logging
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from time import time
from uuid import uuid4

import pytest
from appium.webdriver.webdriver import WebDriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

from uiautomation.drivers.ios_driver import IOSDriver, IOSDriverConfig, SystemApps
from uiautomation.pages.calendar import CalendarHomePage, CalendarOnboardingPage, NewEventPage
from uiautomation.pages.files import FilesPage
from uiautomation.pages.maps import MapsPage
from uiautomation.pages.messages import ComposeMessagePage, ConversationPage, MessagesHomePage
from uiautomation.pages.photos import PhotosLibraryPage
from uiautomation.pages.reminders import NewReminderPage, RemindersHomePage
from uiautomation.pages.safari import SafariPage
from uiautomation.pages.settings import SettingsHomePage, WifiSettingsPage
from uiautomation.utils import terminal_output
from uiautomation.utils.app_launcher import AppLauncher
from uiautomation.utils.appium_service import is_local_appium_url
from uiautomation.utils.failure_artifacts import TestTimeout, artifact_links, capture_failure
from uiautomation.utils.local_site import serve_directory
from uiautomation.utils.parallel import worker_slot
from uiautomation.utils.run_reporting import RunReport
from uiautomation.utils.selection import APPS, apps_of_test
from uiautomation.utils.simulator_control import (
    APPEARANCES,
    CONTENT_SIZES,
    boot_worker_simulator,
    clear_simulator_location,
    ensure_worker_simulator,
    get_preferred_simulator,
    get_ui_setting,
    reset_location_permission,
    reset_simulator_app_state,
    set_simulator_location,
    set_ui_setting,
    stop_stray_wda,
)
from uiautomation.utils.simulator_health import wait_for_simulators
from uiautomation.utils.ui_snapshots import save_snapshot
from uiautomation.utils.wda_setup import (
    ensure_prebuilt_wda,
    has_prebuilt_wda,
    slot_wda_build,
    slot_wda_path,
)

# -------------------------------------------------------------------------
# Configuration
# -------------------------------------------------------------------------


RUN_DIRECTORY = pytest.StashKey[Path]()
ACTIVE_DRIVER = pytest.StashKey[WebDriver]()
RUN_REPORT = pytest.StashKey[RunReport]()
TEST_STARTED = pytest.StashKey[float]()
SESSION_STARTING = pytest.StashKey[bool]()
# ios_driver, plus fixtures that request it lazily via getfixturevalue.
SESSION_FIXTURES = ("ios_driver", "maps_home", "lifecycle_simulator")
CALENDAR_LAUNCH_TIMEOUT = 30
# Extra time for the test that starts the Appium session: a new simulator's first
# WebDriverAgent launch takes over a minute, more when several start at once.
SESSION_START_BUDGET_SECONDS = 300
APPLE_PARK_COORDINATES = (37.3349, -122.00902)
# Seconds WebDriverAgent waits for an app to go idle before each action (XCUITest setting).
DEFAULT_IDLE_TIMEOUT = 10.0
# Zero makes WebDriverAgent skip idle checks entirely; see the maps_home fixture.
MAPS_IDLE_TIMEOUT = 0.0
# simctl ui settings a run may change, with the option that selects each.
DISPLAY_SETTINGS = {"appearance": "--appearance", "content_size": "--content-size"}
# Opt-in suites that own data or guidance on one explicitly named simulator.
SERIAL_ONLY_FLAGS = ("--run-lifecycle", "--run-maps-navigation")
# Larger screenshots stay as links so emailed HTML reports fit the 10 MB attachment limit.
MAX_EMBEDDED_SCREENSHOT_BYTES = 2 * 1024 * 1024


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
        help="iOS platform version (default: best available simulator runtime)",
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


def pytest_configure(config: pytest.Config) -> None:
    """Assign a unique artifact location; simulator runs first wait for runtimes to settle."""
    if config.getoption("--udid") and any(map(config.getoption, DISPLAY_SETTINGS.values())):
        raise pytest.UsageError("--appearance and --content-size need a simulator, not --udid")
    if config.getoption("--run-integration") and config.getoption("numprocesses", default=0):
        if config.getoption("--udid"):
            raise pytest.UsageError("Physical devices run serially: use -n 0 with --udid.")
        if not is_local_appium_url(config.getoption("--appium-server")):
            raise pytest.UsageError(
                "Parallel simulator runs start a local Appium per worker; "
                "use -n 0 with a remote --appium-server."
            )
        # These suites only run when opted in, so rejecting the flags covers them before
        # any worker starts (a worker-side error would crash xdist instead).
        # "load" hands each worker a contiguous chunk up front, so one worker can own every
        # slow device test while another finishes its unit tests and idles. Workstealing
        # lets idle workers take queued tests. xdist reads this later (its configure is
        # trylast); other explicit --dist modes are kept.
        if config.getoption("dist", default=None) == "load":
            config.option.dist = "worksteal"
        serial_only = [flag for flag in SERIAL_ONLY_FLAGS if config.getoption(flag)]
        if serial_only:
            raise pytest.UsageError(
                f"{', '.join(serial_only)} tests use one named simulator and run serially: "
                "use -n 0."
            )
    config.stash[RUN_DIRECTORY] = Path(config.getoption("--artifacts-dir")).resolve() / uuid4().hex
    recorder = RunReport(
        config.stash[RUN_DIRECTORY],
        config.rootpath,
        config.getoption("--run-integration"),
        {
            "kind": "physical" if config.getoption("--udid") else "simulator",
            "device_name": config.getoption("--device-name"),
            "platform_version": config.getoption("--platform-version"),
        },
    )
    config.stash[RUN_REPORT] = recorder
    config.pluginmanager.register(recorder, "uiautomation-run-report")
    terminal_output.register(config)
    _wait_for_simulators(config)


def _wait_for_simulators(config: pytest.Config) -> None:
    """Hold a simulator run while macOS re-mounts runtimes, as it does after an update.

    Runs once, before xdist starts workers, so the wait is shared and a failure is a
    clean usage error rather than a worker crash.
    """
    if (
        not config.getoption("--run-integration")
        or config.getoption("--udid")
        or hasattr(config, "workerinput")
    ):
        return
    try:
        wait_for_simulators(config.getoption("--platform-version"))
    except RuntimeError as error:
        raise pytest.UsageError(str(error)) from error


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


# -------------------------------------------------------------------------
# Collection Policy
# -------------------------------------------------------------------------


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


def pytest_collection_finish(session: pytest.Session) -> None:
    """Build WDA before fixtures start, outside per-test timeouts."""
    # fixturenames includes indirect fixtures, so this means "will start a session".
    if _uses_prebuilt_wda(session.config) and any(map(_starts_session, session.items)):
        _prepare_wda(session.config)
        _prepare_worker_simulator(session.config)


def _prepare_worker_simulator(config: pytest.Config) -> None:
    """Create and boot a parallel worker's simulator before any test timer starts.

    A new simulator's first boot takes about 40 s, which would otherwise count against
    the first test's timeout.
    """
    slot = worker_slot(config)
    if slot is None:
        return
    base = get_preferred_simulator(
        config.getoption("--device-name"), config.getoption("--platform-version")
    )
    # simctl calls from several workers at once can hang CoreSimulator for 30 s or more,
    # so workers take turns preparing; the session then skips its own reset.
    with _exclusive(_wda_derived_data().parent / ".simulator-prep.lock"):
        worker = boot_worker_simulator(base, slot.index)
        if _resets_simulator_state(config):
            reset_simulator_app_state(worker.udid)
    slot_wda_build(_wda_derived_data(), slot.index)


def pytest_sessionstart(session: pytest.Session) -> None:
    """Record the base target on a parallel run's controller, which starts no session."""
    config = session.config
    if not (
        config.getoption("numprocesses", default=0)
        and not hasattr(config, "workerinput")
        and _uses_prebuilt_wda(config)
    ):
        return
    try:
        base = get_preferred_simulator(
            config.getoption("--device-name"), config.getoption("--platform-version")
        )
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # Metadata only: workers report the real failure when they resolve their target.
        return
    config.stash[RUN_REPORT].set_target(base.name, base.platform_version)


def _uses_prebuilt_wda(config: pytest.Config) -> bool:
    """Simulator runs against a local Appium use a WDA build made before tests start."""
    return (
        bool(config.getoption("--run-integration"))
        and not config.getoption("--udid")
        and not config.option.collectonly
        and is_local_appium_url(config.getoption("--appium-server"))
    )


def _prepare_wda(config: pytest.Config) -> None:
    """Build WDA outside per-test timeouts; a first build takes minutes."""
    derived_data = _wda_derived_data()
    if has_prebuilt_wda(derived_data):
        return
    # Parallel workers collect at the same time: one builds, the rest wait and reuse it.
    with _exclusive(derived_data.parent / ".wda-build.lock"):
        if not has_prebuilt_wda(derived_data):
            _build_wda(config, derived_data)


@contextmanager
def _exclusive(lock_path: Path) -> Generator[None, None, None]:
    """Hold a lock shared by all pytest processes on this machine."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _resets_simulator_state(config: pytest.Config) -> bool:
    return not (config.getoption("--skip-simulator-state-reset") or config.getoption("--no-reset"))


def _wda_derived_data() -> Path:
    return Path(IOSDriverConfig().derived_data_path or "").resolve()


def _build_wda(config: pytest.Config, derived_data: Path) -> None:
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(
            "Building WebDriverAgent for simulators (first run or after an Xcode/Appium "
            "update; up to 10 minutes)..."
        )
    try:
        ensure_prebuilt_wda(derived_data)
    except subprocess.CalledProcessError as error:
        tail = "\n".join((error.stderr or error.stdout or "").splitlines()[-20:])
        raise pytest.UsageError(f"WebDriverAgent build failed:\n{tail}") from error
    except subprocess.TimeoutExpired as error:
        raise pytest.UsageError("WebDriverAgent build exceeded 10 minutes.") from error


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids: list[str]) -> None:
    """Keep controller selection metadata when workers own collection."""
    node.config.stash[RUN_REPORT].record_selection(ids)


# -------------------------------------------------------------------------
# Driver Fixtures
# -------------------------------------------------------------------------


@pytest.fixture(scope="session")
def driver_config(request) -> IOSDriverConfig:
    """
    Create driver configuration from command line options.

    Returns:
        IOSDriverConfig instance.
    """
    udid = request.config.getoption("--udid")
    team_id = request.config.getoption("--team-id")
    device_name = request.config.getoption("--device-name")
    platform_version = request.config.getoption("--platform-version")

    slot = worker_slot(request.config)
    appium_server_url = request.config.getoption("--appium-server")
    if udid is None:
        preferred_simulator = get_preferred_simulator(device_name, platform_version)
        if slot is not None:
            # Each parallel worker gets its own simulator of the same model and runtime.
            preferred_simulator = ensure_worker_simulator(preferred_simulator, slot.index)
            appium_server_url = slot.appium_url
        device_name = preferred_simulator.name
        platform_version = preferred_simulator.platform_version
    else:
        defaults = IOSDriverConfig()
        device_name = device_name or defaults.device_name
        platform_version = platform_version or defaults.platform_version

    config = IOSDriverConfig(
        device_name=device_name,
        platform_version=platform_version,
        appium_server_url=appium_server_url,
        wda_local_port=slot.wda_port if slot else None,
        derived_data_path=str(
            slot_wda_path(_wda_derived_data(), slot.index) if slot else _wda_derived_data()
        ),
        mjpeg_server_port=slot.mjpeg_port if slot else None,
        no_reset=request.config.getoption("--no-reset"),
        # Parallel workers were reset during collection (see _prepare_worker_simulator).
        reset_simulator_state=slot is None
        and not request.config.getoption("--skip-simulator-state-reset"),
        restart_simulator=request.config.getoption("--restart-simulator"),
        open_simulator_app=not request.config.getoption("--headless-simulator"),
        appium_log_path=str(request.config.stash[RUN_DIRECTORY] / "appium.log"),
        prebuild_wda_for_simulator=_uses_prebuilt_wda(request.config),
        udid=udid,
        xcode_org_id=team_id,
    )

    # Warn if physical device without team ID
    if udid and not team_id:
        print("\n⚠️  WARNING: Physical device UDID provided without --team-id.")
        print("   WebDriverAgent signing may fail. Get your Team ID from:")
        print("   Xcode > Preferences > Accounts > Your Apple ID > Team ID\n")

    return config


@pytest.fixture(scope="session")
def ios_driver(
    request: pytest.FixtureRequest, driver_config: IOSDriverConfig
) -> Generator[IOSDriver, None, None]:
    """
    Create and manage iOS driver session for entire test session.

    Yields:
        IOSDriver instance.
    """
    # Only the first test to request the session gets the start-up budget.
    request.config.stash[SESSION_STARTING] = True
    driver = IOSDriver(config=driver_config)
    originals: dict[str, str] = {}
    try:
        driver.start()
        if driver_config.udid and not request.config.getoption("--udid"):
            for setting, option in DISPLAY_SETTINGS.items():
                value = request.config.getoption(option)
                if value is not None:
                    originals[setting] = get_ui_setting(driver_config.udid, setting)
                    set_ui_setting(driver_config.udid, setting, value)
        yield driver
    finally:
        # Put the simulator's own display settings back, even after a failed run.
        for setting, value in originals.items():
            try:
                set_ui_setting(str(driver_config.udid), setting, value)
            except (OSError, subprocess.SubprocessError):
                logging.getLogger(__name__).exception("Unable to restore %s", setting)
        driver.quit()
        # Appium leaves WDA's xcodebuild running after the session. It holds the simulator,
        # which makes the next run's simctl calls hang, and port 8100, which a serial run on
        # another simulator needs. Simulators stay booted, so only WDA is stopped.
        if (
            driver_config.udid
            and request.config.getoption("--udid") is None
            and is_local_appium_url(request.config.getoption("--appium-server"))
        ):
            try:
                stop_stray_wda(driver_config.udid)
            except (OSError, subprocess.SubprocessError):
                logging.getLogger(__name__).exception("Unable to stop WebDriverAgent")


@pytest.fixture(scope="function")
def driver(ios_driver: IOSDriver):
    """
    Provide the underlying WebDriver for individual tests.

    App-specific fixtures establish state; this fixture reuses the session.

    Returns:
        Appium WebDriver instance.
    """
    return ios_driver.driver


@pytest.fixture(scope="session")
def is_simulator(request) -> bool:
    """
    Return whether current test target is an iOS simulator.

    Returns:
        True for simulator runs, False for physical devices.
    """
    return request.config.getoption("--udid") is None


@pytest.fixture
def ui_snapshot(request: pytest.FixtureRequest, driver: WebDriver):
    """Save a normalized snapshot of the current screen beside this run's ``run.json``.

    Call it last in a test: on iOS 27 a full page source can disturb later visibility
    checks in the same app launch.
    """

    def save(screen: str) -> Path:
        return save_snapshot(request.config.stash[RUN_DIRECTORY], screen, driver.page_source)

    return save


@pytest.fixture(scope="function")
def app_launcher(driver) -> AppLauncher:
    """
    Provide app launcher utility.

    Returns:
        AppLauncher instance.
    """
    return AppLauncher(driver)


# -------------------------------------------------------------------------
# App-Specific Fixtures
# -------------------------------------------------------------------------


@pytest.fixture(scope="function")
def settings_app(
    request, driver, app_launcher: AppLauncher
) -> Generator[SettingsHomePage, None, None]:
    """
    Launch Settings app and provide home page object.

    Yields:
        SettingsHomePage instance.
    """
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.SETTINGS))
    app_launcher.terminate(SystemApps.SETTINGS)
    app_launcher.launch(SystemApps.SETTINGS)
    settings_home = SettingsHomePage(driver)

    # Wait for Settings to be visually ready.
    settings_home.assert_home_visually_ready()

    yield settings_home


@pytest.fixture(scope="function")
def calendar_home(
    request, driver, app_launcher: AppLauncher
) -> Generator[CalendarHomePage, None, None]:
    """
    Launch Calendar app and provide home page object.

    Handles first-time onboarding screens automatically by dismissing
    location permissions and any other intro screens.

    Yields:
        CalendarHomePage instance.
    """
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.CALENDAR))
    app_launcher.terminate(SystemApps.CALENDAR)
    app_launcher.launch(SystemApps.CALENDAR)

    # Handle onboarding screens (location permission, notifications, etc.)
    onboarding = CalendarOnboardingPage(driver)
    # A cold first launch on a new or busy simulator exceeds the default 10 s wait; the
    # wait ends as soon as home appears.
    assert onboarding.dismiss_all_onboarding(timeout=CALENDAR_LAUNCH_TIMEOUT), (
        "Failed to dismiss Calendar onboarding"
    )

    calendar_page = CalendarHomePage(driver)
    assert calendar_page.is_on_calendar_home(), "Failed to reach Calendar home"

    yield calendar_page


@pytest.fixture
def calendar_draft(request: pytest.FixtureRequest, calendar_home: CalendarHomePage) -> NewEventPage:
    """Own one Calendar editor, registering discard before opening it."""
    editor = NewEventPage(calendar_home.driver)
    request.addfinalizer(editor.discard)
    return calendar_home.tap_add_event()


@pytest.fixture
def messages_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> Generator[MessagesHomePage, None, None]:
    """Launch Messages and return to its list without changing existing drafts."""
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.MESSAGES))
    app_launcher.terminate(SystemApps.MESSAGES)
    app_launcher.launch(SystemApps.MESSAGES)
    conversation = ConversationPage(driver)
    if conversation.is_element_visible(conversation.BACK_BUTTON, timeout=1):
        conversation.go_back()
    home = MessagesHomePage(driver)
    home.wait_until_ready()
    yield home


@pytest.fixture(scope="session")
def fixture_site(request: pytest.FixtureRequest) -> Generator[str, None, None]:
    """Serve tests/integration/fixtures/site on 127.0.0.1 for Safari-based tests."""
    if request.config.getoption("--udid"):
        pytest.skip("A physical device cannot reach this Mac's localhost")
    with serve_directory(
        request.config.rootpath / "tests" / "integration" / "fixtures" / "site"
    ) as url:
        yield url


@pytest.fixture
def safari_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> SafariPage:
    """Relaunch Safari past its first-launch notices to a usable address bar."""
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.SAFARI))
    app_launcher.terminate(SystemApps.SAFARI)
    app_launcher.launch(SystemApps.SAFARI)
    page = SafariPage(driver)
    page.wait_until_ready()
    return page


@pytest.fixture
def files_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> FilesPage:
    """Relaunch Files to its document browser."""
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.FILES))
    app_launcher.terminate(SystemApps.FILES)
    app_launcher.launch(SystemApps.FILES)
    page = FilesPage(driver)
    page.wait_until_ready()
    return page


@pytest.fixture
def photos_library(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> PhotosLibraryPage:
    """Relaunch Photos past What's New and permission prompts to the Library grid."""
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.PHOTOS))
    app_launcher.terminate(SystemApps.PHOTOS)
    app_launcher.launch(SystemApps.PHOTOS)
    library = PhotosLibraryPage(driver)
    library.wait_until_ready()
    return library


@pytest.fixture
def reminders_home(
    request: pytest.FixtureRequest, driver: WebDriver, app_launcher: AppLauncher
) -> RemindersHomePage:
    """Relaunch Reminders past first-launch screens to its lists overview."""
    request.addfinalizer(lambda: app_launcher.terminate(SystemApps.REMINDERS))
    app_launcher.terminate(SystemApps.REMINDERS)
    app_launcher.launch(SystemApps.REMINDERS)
    home = RemindersHomePage(driver)
    home.wait_until_ready()
    return home


@pytest.fixture
def reminder_draft(
    request: pytest.FixtureRequest, reminders_home: RemindersHomePage
) -> NewReminderPage:
    """Register the discard before opening a test-owned, unsaved New Reminder sheet."""
    request.addfinalizer(NewReminderPage(reminders_home.driver).discard)
    return reminders_home.open_new_reminder()


@pytest.fixture
def message_draft(
    request: pytest.FixtureRequest, messages_home: MessagesHomePage
) -> ComposeMessagePage:
    """Register cleanup before opening a test-owned, unsent compose sheet."""
    page = ComposeMessagePage(messages_home.driver)
    request.addfinalizer(page.discard)
    return messages_home.open_compose()


@pytest.fixture
def maps_home(
    request: pytest.FixtureRequest, is_simulator: bool
) -> Generator[MapsPage, None, None]:
    """Use Apple Park for each Maps test and restore simulator state afterward."""
    if not is_simulator:
        pytest.skip("Maps coverage requires a simulator")
    driver: WebDriver = request.getfixturevalue("driver")
    launcher: AppLauncher = request.getfixturevalue("app_launcher")
    udid = driver.capabilities["udid"]
    page: MapsPage | None = None

    def reset_permission() -> None:
        reset_location_permission(udid, SystemApps.MAPS.value)
        if page is not None:
            active_page = page
            try:
                WebDriverWait(driver, 3, poll_frequency=0.2).until(
                    lambda _: active_page.dismiss_known_onboarding("deny")
                )
            except TimeoutException:
                pass

    # Maps can keep animating, and XCTest then waits for it to go idle around every tap.
    # A short timeout is not enough: WebDriverAgent bounds the event-loop wait with it, but
    # the animation wait that follows can still run 20-35 s, which pushed cold first runs
    # past the test timeout. Zero skips the checks entirely, as the Swift suite does for
    # Maps; Maps page objects wait for explicit state. Registered first so it is restored
    # last, after the cleanup taps below.
    previous_idle = driver.get_settings().get("waitForIdleTimeout", DEFAULT_IDLE_TIMEOUT)
    request.addfinalizer(lambda: driver.update_settings({"waitForIdleTimeout": previous_idle}))
    driver.update_settings({"waitForIdleTimeout": MAPS_IDLE_TIMEOUT})
    request.addfinalizer(lambda: clear_simulator_location(udid))
    request.addfinalizer(reset_permission)
    request.addfinalizer(lambda: launcher.terminate(SystemApps.MAPS))
    launcher.terminate(SystemApps.MAPS)
    reset_permission()
    set_simulator_location(udid, *APPLE_PARK_COORDINATES)
    launcher.launch(SystemApps.MAPS)
    page = MapsPage(driver)
    permission = getattr(request, "param", "deny")
    if permission not in ("allow", "deny"):
        raise ValueError("Maps permission must be allow or deny")
    page.wait_until_ready(permission)
    request.addfinalizer(page.close_to_home)
    yield page


# -------------------------------------------------------------------------
# Opt-In Guards and State Restoration
# -------------------------------------------------------------------------


@pytest.fixture
def lifecycle_simulator(request: pytest.FixtureRequest, is_simulator: bool) -> None:
    """Require an explicit simulator selection before accessing writable app data."""
    if not request.config.getoption("--run-lifecycle"):
        pytest.skip("Owned-data tests require --run-lifecycle")
    if not is_simulator:
        pytest.skip("Owned-data lifecycle tests require a simulator")
    if request.config.getoption("--device-name") is None:
        raise pytest.UsageError("Lifecycle tests require --device-name for an isolated simulator")


@pytest.fixture
def maps_navigation_guard(request: pytest.FixtureRequest, is_simulator: bool) -> None:
    """Require explicit opt-in and simulator selection before starting guidance."""
    if not request.config.getoption("--run-maps-navigation"):
        pytest.skip("Maps navigation test requires --run-maps-navigation")
    if not is_simulator:
        pytest.skip("Maps navigation test requires a simulator")
    if request.config.getoption("--device-name") is None:
        raise pytest.UsageError("Maps navigation test requires --device-name")


@pytest.fixture
def apple_park_maps(
    request: pytest.FixtureRequest, maps_navigation_guard: None, maps_home: MapsPage
) -> MapsPage:
    """Recenter at the shared Apple Park location and own navigation cleanup."""
    request.addfinalizer(maps_home.end_navigation)
    maps_home.recenter_at_apple_park()
    return maps_home


@pytest.fixture
def restored_wifi(request, settings_app: SettingsHomePage, is_simulator: bool) -> WifiSettingsPage:
    """Restore radio state even when a test or enabling Wi-Fi fails."""
    if is_simulator:
        pytest.skip("Wi-Fi radio controls require physical hardware")
    page = settings_app.go_to_wifi()
    initial_state = page.is_wifi_enabled()

    def restore() -> None:
        if initial_state:
            page.enable_wifi()
        else:
            page.disable_wifi()

    request.addfinalizer(restore)
    return page


# -------------------------------------------------------------------------
# Failure Artifacts
# -------------------------------------------------------------------------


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

    if report.failed:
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


def _starts_session(item: pytest.Item) -> bool:
    """Whether running this test can start the shared Appium session.

    ``fixturenames`` covers static and indirect requests; SESSION_FIXTURES covers plugin
    fixtures that load ``driver`` lazily so they can skip or check guards first.
    """
    return any(name in getattr(item, "fixturenames", ()) for name in SESSION_FIXTURES)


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
