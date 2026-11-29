"""Normalized accessibility-tree snapshots of app screens, for comparing iOS runtimes.

A snapshot keeps what identifies a screen's UI (element type, identifier, label) and
drops what changes from run to run: positions, values, generated IDs, digits, times,
dates and the keyboard. Two runtimes' snapshots of the same screen then differ only where the UI
changed. The raw page source is kept beside each snapshot and re-read with the current
rules, so improved rules also apply to runtimes that can no longer be run.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ElementTree
from collections import Counter
from pathlib import Path

SNAPSHOT_FOLDER = "snapshots"
SCHEMA_VERSION = 1
MAX_TEXT = 80
# Structure every screen has; it says nothing about the app.
_SKIPPED_TYPES = {"Application", "Window"}
# The keyboard's keys appear whenever a field has focus and are not the app's UI.
_SKIPPED_SUBTREES = {"Keyboard"}
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_WEEKDAYS = "Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
_SHORT_DATE_WORDS = "Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Mon|Tue|Wed|Thu|Fri|Sat|Sun"
# Whole words only, so "Month" or "Sunset" stay as they are; abbreviations may end in ".".
_DATE_WORDS = re.compile(
    rf"\b(?:(?:{_MONTHS}|{_WEEKDAYS}|Today|Yesterday|Tomorrow)\b|(?:{_SHORT_DATE_WORDS})\b\.?)"
)
# Generated per launch: UUIDs (Reminders' list cells, Safari's windows) and memory
# addresses (Maps' "IOSCardsOverlay<0x10ab3c0d0>").
_UUIDS = re.compile(
    r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b"
)
_ADDRESSES = re.compile(r"\b0x[0-9A-Fa-f]+\b")
# Clock times such as "2:46 PM", "14:05" or "9 AM", which differ with the time of day.
_TIMES = re.compile(r"\b\d{1,2}(?::\d{2})?\s?[AP]M\b|\b\d{1,2}:\d{2}\b")
_SCREEN_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def normalize_text(text: str) -> str:
    """Remove what changes between runs: digits, dates, direction marks, extra spaces."""
    text = text.replace("\u200e", "").replace("\u200f", "")
    text = _UUIDS.sub("<id>", text)
    text = _ADDRESSES.sub("<address>", text)
    text = _DATE_WORDS.sub("<date>", text)
    text = _TIMES.sub("<time>", text)
    text = re.sub(r"\d+", "#", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_TEXT]


def screen_elements(page_source: str) -> Counter[str]:
    """Count the visible elements of a page source by type, identifier and label.

    Each element becomes ``"Type: identifier | label"`` (the label is left out when it
    repeats the identifier). Elements with neither are structure and are skipped.
    """
    root = ElementTree.fromstring(page_source)
    elements: Counter[str] = Counter()

    def walk(node: ElementTree.Element) -> None:
        kind = node.get("type", node.tag).removeprefix("XCUIElementType")
        if kind in _SKIPPED_SUBTREES:
            return
        if node.get("visible") == "true" and kind not in _SKIPPED_TYPES:
            name = normalize_text(node.get("name") or "")
            label = normalize_text(node.get("label") or "")
            if name or label:
                text = name if not label or label == name else f"{name} | {label}"
                elements[f"{kind}: {text.removeprefix(' | ')}"] += 1
        for child in node:
            walk(child)

    walk(root)
    return elements


def save_snapshot(run_directory: Path, screen: str, page_source: str) -> Path:
    """Write a screen's snapshot, and its raw page source, beside the run's ``run.json``.

    Args:
        run_directory: The run's artifact folder (where ``run.json`` is written).
        screen: Short lowercase name such as ``settings-home``.
        page_source: The page source XML returned by Appium.
    """
    if not _SCREEN_NAME.match(screen):
        raise ValueError(f"Screen names are lowercase words joined by hyphens: {screen!r}")
    folder = run_directory / SNAPSHOT_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{screen}.json"
    (folder / f"{screen}.xml").write_text(page_source, encoding="utf-8")
    elements = screen_elements(page_source)
    path.write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "screen": screen,
                "elements": dict(sorted(elements.items())),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def load_snapshots(run_directory: Path) -> dict[str, Counter[str]]:
    """Read every screen snapshot saved in a run's folder; unreadable files are skipped.

    Where the raw page source was kept, it is normalized again with the current rules.
    """
    snapshots: dict[str, Counter[str]] = {}
    for path in sorted((run_directory / SNAPSHOT_FOLDER).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            elements = data["elements"]
            if data.get("schema_version") != SCHEMA_VERSION or not isinstance(elements, dict):
                continue
            source = path.with_suffix(".xml")
            snapshots[str(data["screen"])] = (
                screen_elements(source.read_text(encoding="utf-8"))
                if source.is_file()
                else Counter({str(key): int(count) for key, count in elements.items()})
            )
        except (OSError, ValueError, KeyError, TypeError, ElementTree.ParseError):
            continue
    return snapshots


def diff_elements(before: Counter[str], after: Counter[str]) -> tuple[Counter[str], Counter[str]]:
    """Elements added and removed between two snapshots of one screen, with counts."""
    return after - before, before - after
