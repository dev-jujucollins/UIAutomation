"""Shared stash keys and simulator session settings."""

from pathlib import Path

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.utils.run_reporting import RunReport

RUN_DIRECTORY = pytest.StashKey[Path]()
ACTIVE_DRIVER = pytest.StashKey[WebDriver]()
RUN_REPORT = pytest.StashKey[RunReport]()
TEST_STARTED = pytest.StashKey[float]()
SESSION_STARTING = pytest.StashKey[bool]()
# ios_driver, plus fixtures that request it lazily via getfixturevalue.
SESSION_FIXTURES = ("ios_driver", "maps_home", "lifecycle_simulator")

# Extra time for the test that starts the Appium session: a new simulator's first
# WebDriverAgent launch takes over a minute, more when several start at once.
SESSION_START_BUDGET_SECONDS = 300

# simctl ui settings a run may change, with the option that selects each.
DISPLAY_SETTINGS = {"appearance": "--appearance", "content_size": "--content-size"}


def _starts_session(item: pytest.Item) -> bool:
    """Whether running this test can start the shared Appium session.

    ``fixturenames`` covers static and indirect requests; SESSION_FIXTURES covers plugin
    fixtures that load ``driver`` lazily so they can skip or check guards first.
    """
    return any(name in getattr(item, "fixturenames", ()) for name in SESSION_FIXTURES)
