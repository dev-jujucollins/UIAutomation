"""App names choose tests the same way in both suites."""

import pytest

from uiautomation.utils.selection import apps_of_test, split_python_targets, swift_targets


@pytest.mark.parametrize(
    "path, name, apps",
    [
        ("tests/integration/test_calendar.py", "test_tap_today", {"calendar"}),
        ("tests/integration/test_locator_health.py", "test_maps_home_locators", {"maps"}),
        ("tests/integration/test_calendar_lifecycle.py", "test_event[ascii]", {"calendar"}),
        ("tests/unit/test_settings_home.py", "test_readiness", {"settings"}),
        ("tests/integration/test_accessibility_labels.py", "test_detector_reports", set()),
    ],
)
def test_tests_belong_to_apps_by_file_and_function_name(path, name, apps) -> None:
    assert apps_of_test(path, name) == apps


def test_python_words_split_into_apps_and_test_ids() -> None:
    words = ["Maps", "tests/unit/test_cli.py", "tests/integration/test_maps.py::test_search"]
    assert split_python_targets(words) == (
        ["maps"],
        ["tests/unit/test_cli.py", "tests/integration/test_maps.py::test_search"],
    )
    with pytest.raises(ValueError, match="'mail' is not an app"):
        split_python_targets(["mail"])


def test_swift_words_map_apps_to_classes() -> None:
    assert swift_targets(["files", "FilesTests/testFilesBrowserIsReady"]) == [
        "FilesTests",
        "FilesTests/testFilesBrowserIsReady",
    ]
