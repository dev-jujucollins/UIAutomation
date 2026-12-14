"""Choose tests by app name, the same way in the Python and Swift suites.

``uiautomation smoke calendar maps`` and ``uiautomation swift calendar`` both run just
those apps' tests. Anything else on the command line must be a test ID.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

# Apps with test suites, as typed on the command line.
APPS: tuple[str, ...] = (
    "settings",
    "calendar",
    "contacts",
    "messages",
    "maps",
    "reminders",
    "safari",
    "photos",
    "files",
)


def app_name(text: str) -> str | None:
    """The app a command-line word names, case-insensitively, else None."""
    word = text.strip().lower()
    return word if word in APPS else None


def is_pytest_id(text: str) -> bool:
    """Whether a word is a pytest path or node ID, e.g. tests/integration/test_maps.py::test_x."""
    return "::" in text or "/" in text or text.endswith(".py")


def split_python_targets(words: Iterable[str]) -> tuple[list[str], list[str]]:
    """Split command-line words into app names and pytest IDs.

    Raises:
        ValueError: A word is neither an app nor a test ID.
    """
    apps: list[str] = []
    tests: list[str] = []
    for word in words:
        if (app := app_name(word)) is not None:
            apps.append(app)
        elif is_pytest_id(word):
            tests.append(word)
        else:
            raise ValueError(
                unknown_target(word, "a test path or ID such as tests/integration/test_maps.py")
            )
    return apps, tests


def swift_targets(words: Iterable[str]) -> list[str]:
    """App names become their Swift test class; class and Class/method names pass through."""
    return [f"{app.capitalize()}Tests" if (app := app_name(word)) else word for word in words]


def unknown_target(word: str, other: str) -> str:
    return f"{word!r} is not an app ({', '.join(APPS)}) or {other}."


def apps_of_test(path: str | Path, name: str) -> set[str]:
    """Apps a pytest test belongs to, from its file and function names.

    ``test_calendar.py::test_tap_today`` and ``test_locator_health.py::test_maps_home_locators``
    belong to Calendar and Maps.
    """
    words = Path(path).stem.split("_") + name.split("[", 1)[0].split("_")
    return {word for word in words if word in APPS}


# Words that read wrong when only the first letter is capitalized.
SPELLINGS = {"wda": "WDA", "wifi": "Wi-Fi", "cli": "CLI", "html": "HTML", "xcresult": "xcresult"}


def describe(nodeid: str, path: str | None = None) -> tuple[str, str]:
    """Turn a node ID into (area, title).

    ``tests/integration/test_calendar_lifecycle.py::TestEvents::test_add_event[light]``
    becomes ``("Calendar lifecycle", "add event (light)")``. ``path`` overrides the file
    part, which pytest leaves empty for files outside the root directory.
    """
    # Parameters come last and may themselves contain "::" or brackets.
    base, _, params = nodeid.partition("[")
    node_path, *parts = base.split("::")
    path = path or node_path
    words = [SPELLINGS.get(word, word) for word in Path(path).stem.removeprefix("test_").split("_")]
    area = " ".join(words)
    area = area[:1].upper() + area[1:]
    function = parts[-1] if parts else ""
    title = function.removeprefix("test_").replace("_", " ")
    if params:
        values = [value for value in params.removesuffix("]").split("-") if value]
        title += f" ({', '.join(values)})"
    return area, title
