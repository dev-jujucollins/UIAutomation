"""Exercise ownership checks on rendered fixture images without a Photos library."""

from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, call

import pytest
from PIL import Image
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.wait import WebDriverWait

from tests.integration import test_photos as photos

COLORS = bytes((i * 83) % 256 for i in range(24))


@pytest.mark.parametrize("viewport,side", [((390, 844), 390), ((844, 390), 303)])
def test_stripe_signature_survives_scaling_and_color_shift(tmp_path, viewport, side) -> None:
    fixture = photos._striped_png(tmp_path / "striped.png", COLORS)
    with Image.open(fixture) as image:
        rendered = image.resize((side, side)).point(lambda p: p + 10)
    screen = Image.new("RGBA", viewport)
    screen.paste(rendered, ((viewport[0] - side) // 2, (viewport[1] - side) // 2))
    png = BytesIO()
    screen.save(png, "PNG")
    assert photos._matches_photo(png.getvalue(), COLORS)
    assert not photos._matches_photo(png.getvalue(), COLORS[::-1])


@pytest.fixture
def library_case(monkeypatch, tmp_path: Path):
    """Mock imports and capture the real test's finalizer, including on early failures."""
    request = MagicMock()
    library = request.getfixturevalue.return_value
    library.photo_count.return_value = 1
    library.photo_labels.side_effect = [["existing"], ["existing", "new"], ["existing"]]
    viewer = library.open_photo.return_value
    viewer.driver.get_screenshot_as_png.return_value = photos._striped_png(
        tmp_path / "expected.png", COLORS
    ).read_bytes()
    add_media = MagicMock()
    monkeypatch.setattr(photos, "add_media", add_media)
    monkeypatch.setattr(photos, "AppLauncher", MagicMock())
    monkeypatch.setattr(photos, "token_bytes", lambda _: COLORS)
    monkeypatch.setattr(photos, "WebDriverWait", lambda driver, _: WebDriverWait(driver, 0))

    def run() -> None:
        try:
            photos.test_imported_photo_favorite_and_delete(request, None, tmp_path)
        finally:
            request.addfinalizer.call_args.args[0]()

    return library, viewer, add_media, run


def test_failed_import_never_touches_another_arrival(library_case) -> None:
    library, viewer, add_media, run = library_case
    add_media.side_effect = RuntimeError("import failed")
    with pytest.raises(RuntimeError, match="import failed"):
        run()
    library.open_photo.assert_not_called()
    viewer.delete.assert_not_called()


@pytest.mark.parametrize(
    "after",
    [
        ["existing", "new", "other"],
        ["existing", "new", "new"],
        ["existing", "existing"],
        ["existing", ""],
        ["new"],
    ],
)
def test_ambiguous_or_changed_library_never_opens_an_image(library_case, after) -> None:
    library, viewer, _, run = library_case
    library.photo_labels.side_effect = [["existing"], after]
    with pytest.raises(AssertionError, match="unambiguously"):
        run()
    library.open_photo.assert_not_called()
    viewer.delete.assert_not_called()


def test_matching_label_without_matching_pixels_is_never_mutated(library_case, tmp_path) -> None:
    _, viewer, _, run = library_case
    viewer.driver.get_screenshot_as_png.return_value = photos._striped_png(
        tmp_path / "unrelated.png", COLORS[::-1]
    ).read_bytes()
    with pytest.raises(TimeoutException, match="Cannot verify"):
        run()
    viewer.set_favorite.assert_not_called()
    viewer.delete.assert_not_called()


def test_cleanup_verifies_even_an_identical_label_after_failure(library_case, tmp_path) -> None:
    library, viewer, _, run = library_case
    library.photo_labels.side_effect = [["existing"], ["existing", "new"], ["existing", "new"]]
    screenshot = viewer.driver.get_screenshot_as_png
    replacement = photos._striped_png(tmp_path / "replacement.png", COLORS[::-1]).read_bytes()
    screenshot.side_effect = [screenshot.return_value, replacement, replacement]
    with pytest.raises(TimeoutException, match="Cannot verify"):
        run()
    assert screenshot.call_count == 3
    viewer.set_favorite.assert_called_once_with(True)
    viewer.delete.assert_not_called()


def test_interrupted_test_cleans_only_the_verified_import(library_case) -> None:
    library, viewer, _, run = library_case
    library.photo_labels.side_effect = [["existing"], ["existing", "new"], ["existing", "new"]]
    viewer.set_favorite.side_effect = RuntimeError("Favorite failed")
    with pytest.raises(RuntimeError, match="Favorite failed"):
        run()
    assert library.open_photo.call_args_list == [call("new"), call("new")]
    assert viewer.driver.get_screenshot_as_png.call_count == 2
    viewer.delete.assert_called_once_with()


def test_verified_image_is_checked_before_each_change_and_deleted_once(library_case) -> None:
    library, viewer, _, run = library_case
    run()
    library.wait_for_count.assert_has_calls([call(2), call(1)])
    library.open_photo.assert_called_once_with("new")
    assert viewer.driver.get_screenshot_as_png.call_count == 3
    assert viewer.set_favorite.call_args_list == [call(True), call(False)]
    viewer.delete.assert_called_once_with()
