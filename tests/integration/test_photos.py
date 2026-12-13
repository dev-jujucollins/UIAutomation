"""Photos library and viewer on the simulator's sample photos, plus one imported photo."""

from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path
from secrets import token_bytes

import pytest
from PIL import Image
from selenium.webdriver.support.wait import WebDriverWait

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.pages.photos import PhotosLibraryPage, PhotoViewerPage
from uiautomation.utils.app_launcher import AppLauncher
from uiautomation.utils.simulator_control import add_media

pytestmark = pytest.mark.photos


def _viewer_date(grid_label: str) -> str:
    """'Photo, October 09, 2009, 2:09 PM' -> the viewer's 'October 9, 2009'."""
    date = datetime.strptime(", ".join(grid_label.split(", ")[1:3]), "%B %d, %Y")
    return f"{date:%B} {date.day}, {date.year}"


def _striped_png(path: Path, colors: bytes) -> Path:
    """Give this import a random, visible signature independent of its timestamp."""
    row = Image.frombytes("RGB", (8, 1), colors)
    row.resize((512, 512), Image.Resampling.NEAREST).save(path)
    return path


def _matches_photo(screenshot: bytes, colors: bytes) -> bool:
    """Sample each stripe within the center of the viewer, allowing for insets and tint."""
    if len(colors) != 24:
        return False
    with Image.open(BytesIO(screenshot)) as source:
        width, height = source.size
        if min(width, height) < 64:
            return False
        row = source.crop((0, height // 2, width, height // 2 + 1)).convert("RGB").tobytes()

    # The square photo is centered. Search only close to a full aspect-fit image.
    for percent in range(100, 74, -2):
        size = min(width, height) * percent / 100
        centers = [int(width / 2 + (i - 3.5) * size / 8) for i in range(8)]
        samples = b"".join(row[x * 3 : x * 3 + 3] for x in centers)
        if all(abs(a - b) <= 20 for a, b in zip(samples, colors, strict=True)):
            return True
    return False


def _verify_photo(viewer: PhotoViewerPage, colors: bytes) -> None:
    """Wait for the imported image to render before changing any photo."""
    WebDriverWait(viewer.driver, 3).until(
        lambda driver: _matches_photo(driver.get_screenshot_as_png(), colors),
        "Cannot verify this test's striped photo. Refusing to modify the displayed image.",
    )


def _candidate(before: list[str], after: list[str]) -> str | None:
    """Require an unchanged baseline and one uniquely addressable addition."""
    added = [label for label in after if label not in before]
    if len(added) != 1 or not added[0].strip() or Counter(after) != Counter([*before, added[0]]):
        return None
    return added[0]


@pytest.mark.smoke
def test_photos_library_is_ready(photos_library: PhotosLibraryPage) -> None:
    """Photos reaches its Library grid past What's New and permission prompts."""
    assert photos_library.photo_count() == len(photos_library.photo_labels())


@pytest.mark.journey
def test_open_photo_shows_its_date_and_returns(photos_library: PhotosLibraryPage) -> None:
    """A sample photo opens in the viewer with its capture date; Back returns to the grid."""
    labels = photos_library.photo_labels()
    dated = [label for label in labels if label.count(", ") >= 3]  # has a year: not this year
    assert dated, "Expected the simulator's sample photos"
    viewer = photos_library.open_photo(dated[0])
    assert viewer.shows_text(_viewer_date(dated[0]))
    viewer.go_back()


@pytest.mark.lifecycle
@pytest.mark.regression
def test_imported_photo_favorite_and_delete(
    request: pytest.FixtureRequest, lifecycle_simulator: None, tmp_path: Path
) -> None:
    """An imported photo appears, toggles Favorite, and leaves the library when deleted.

    Deleted photos stay in Recently Deleted for 30 days; that album needs a passcode,
    so tests cannot empty it. Run this only on a disposable, named simulator.
    """
    library: PhotosLibraryPage = request.getfixturevalue("photos_library")
    launcher = AppLauncher(library.driver)

    def relaunch() -> PhotosLibraryPage:
        # The open grid does not pick up simctl imports; a relaunch reloads the library.
        launcher.terminate(SystemApps.PHOTOS)
        launcher.launch(SystemApps.PHOTOS)
        library.wait_until_ready()
        return library

    before_labels = library.photo_labels()
    before = library.photo_count()
    colors = token_bytes(24)
    owned: str | None = None

    def remove_imported() -> None:
        if owned is None:
            return
        # A label can be reused by another photo taken in the same minute.
        if _candidate(before_labels, relaunch().photo_labels()) != owned:
            return
        viewer = library.open_photo(owned)
        _verify_photo(viewer, colors)
        viewer.delete()

    request.addfinalizer(remove_imported)
    add_media(library.driver.capabilities["udid"], _striped_png(tmp_path / "owned.png", colors))
    relaunch().wait_for_count(before + 1)
    candidate = _candidate(before_labels, library.photo_labels())
    if candidate is None:
        raise AssertionError("Cannot identify one new photo unambiguously")

    viewer = library.open_photo(candidate)
    assert viewer.shows_text("Today")
    _verify_photo(viewer, colors)
    owned = candidate
    viewer.set_favorite(True)
    _verify_photo(viewer, colors)
    viewer.set_favorite(False)
    _verify_photo(viewer, colors)
    viewer.delete()
    owned = None
    viewer.go_back()
    relaunch().wait_for_count(before)
    assert candidate not in library.photo_labels()
