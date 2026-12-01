"""Snapshots keep a screen's identifying UI and drop what changes between runs."""

import json
from collections import Counter

import pytest

from uiautomation.utils.ui_snapshots import (
    diff_elements,
    load_snapshots,
    normalize_text,
    save_snapshot,
    screen_elements,
)

SOURCE = """<?xml version="1.0" encoding="UTF-8"?>
<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" name="Reminders" label="Reminders" visible="true">
    <XCUIElementTypeWindow type="XCUIElementTypeWindow" visible="true">
      <XCUIElementTypeButton type="XCUIElementTypeButton" name="New Reminder" label="New Reminder" visible="true" x="1"/>
      <XCUIElementTypeCell type="XCUIElementTypeCell" name="Reminders, 3 reminders" label="Reminders, 3 reminders" visible="true"/>
      <XCUIElementTypeStaticText type="XCUIElementTypeStaticText" name="today-label" label="Saturday, November 28" visible="true"/>
      <XCUIElementTypeStaticText type="XCUIElementTypeStaticText" label="&#x200E;apple.com" visible="true"/>
      <XCUIElementTypeButton type="XCUIElementTypeButton" name="Hidden" label="Hidden" visible="false"/>
      <XCUIElementTypeOther type="XCUIElementTypeOther" visible="true"/>
      <XCUIElementTypeKeyboard type="XCUIElementTypeKeyboard" visible="true">
        <XCUIElementTypeKey type="XCUIElementTypeKey" name="q" label="q" visible="true"/>
      </XCUIElementTypeKeyboard>
      <XCUIElementTypeButton type="XCUIElementTypeButton" name="Add List" label="Add List" visible="true"/>
      <XCUIElementTypeButton type="XCUIElementTypeButton" name="Add List" label="Add List" visible="true"/>
    </XCUIElementTypeWindow>
  </XCUIElementTypeApplication>
</AppiumAUT>"""


def test_snapshot_keeps_identity_and_drops_run_to_run_changes() -> None:
    assert screen_elements(SOURCE) == Counter(
        {
            "Button: New Reminder": 1,
            "Cell: Reminders, # reminders": 1,
            "StaticText: today-label | <date>, <date> #": 1,
            "StaticText: apple.com": 1,
            "Button: Add List": 2,
        }
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Today, 2:46 PM", "<date>, <time>"),
        ("9 AM", "<time>"),
        ("14:05, In Progress", "<time>, In Progress"),
        ("Library, 120 Photos", "Library, # Photos"),
        ("Mon, Nov. 3", "<date>, <date> #"),
        ("  Library,\n 120  Photos ", "Library, # Photos"),
        ("Month View", "Month View"),
        ("BC12A3F4-A5B6-4C7D-8E9F-0A1B2C3D4E5F", "<id>"),
        ("Window?UUID=bc12a3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f&x=1", "Window?UUID=<id>&x=#"),
        ("Controller<0x10ab3c0d0>.Overlay<0x7f>", "Controller<<address>>.Overlay<<address>>"),
        ("x" * 200, "x" * 80),
    ],
)
def test_text_normalization(text: str, expected: str) -> None:
    assert normalize_text(text) == expected


def test_saved_snapshots_round_trip_and_bad_files_are_skipped(tmp_path) -> None:
    path = save_snapshot(tmp_path, "reminders-overview", SOURCE)
    assert path == tmp_path / "snapshots" / "reminders-overview.json"
    assert json.loads(path.read_text())["elements"]["Button: Add List"] == 2
    (tmp_path / "snapshots" / "broken.json").write_text("{not json")
    (tmp_path / "snapshots" / "future.json").write_text(
        json.dumps({"schema_version": 99, "screen": "future", "elements": {}})
    )
    snapshots = load_snapshots(tmp_path)
    assert list(snapshots) == ["reminders-overview"]
    assert snapshots["reminders-overview"]["Button: New Reminder"] == 1
    assert load_snapshots(tmp_path / "missing") == {}


@pytest.mark.parametrize("screen", ["", "Settings", "../escape", "maps home"])
def test_screen_names_cannot_escape_the_snapshot_folder(tmp_path, screen: str) -> None:
    with pytest.raises(ValueError, match="lowercase"):
        save_snapshot(tmp_path, screen, SOURCE)


def test_diff_reports_added_and_removed_counts() -> None:
    before = Counter({"Button: Add List": 2, "Button: Edit": 1})
    after = Counter({"Button: Add List": 1, "Button: Share": 1})
    added, removed = diff_elements(before, after)
    assert added == Counter({"Button: Share": 1})
    assert removed == Counter({"Button: Add List": 1, "Button: Edit": 1})


def test_snapshots_are_reread_from_the_raw_source_with_current_rules(tmp_path) -> None:
    """Improved rules apply to old runtimes, whose screens can no longer be captured."""
    save_snapshot(tmp_path, "reminders-overview", SOURCE)
    assert (tmp_path / "snapshots" / "reminders-overview.xml").read_text() == SOURCE
    stored = json.loads((tmp_path / "snapshots" / "reminders-overview.json").read_text())
    stored["elements"] = {"Button: Stale rule output": 1}
    (tmp_path / "snapshots" / "reminders-overview.json").write_text(json.dumps(stored))
    assert load_snapshots(tmp_path)["reminders-overview"] == screen_elements(SOURCE)
    # Without the source, the stored elements are used as saved.
    (tmp_path / "snapshots" / "reminders-overview.xml").unlink()
    assert load_snapshots(tmp_path)["reminders-overview"] == Counter(
        {"Button: Stale rule output": 1}
    )
