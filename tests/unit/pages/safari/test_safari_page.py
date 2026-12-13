"""Safari's launch screen can still have the address editor covering Tabs."""

from unittest.mock import MagicMock, patch

from selenium.webdriver.support.wait import WebDriverWait

from uiautomation.pages.safari import SafariPage


def test_first_launch_exits_editor_and_waits_for_toolbar() -> None:
    page = SafariPage(MagicMock())
    cancel = MagicMock()
    address_bar = MagicMock()
    screen = {page.ADDRESS_FIELD: MagicMock(), page.CANCEL_EDITING: cancel}

    def reveal_toolbar() -> None:
        screen.clear()
        screen[page.ADDRESS_BAR] = address_bar

    cancel.click.side_effect = reveal_toolbar
    with (
        patch.object(page, "_dismiss_known_notice", return_value=False),
        patch.object(page, "_visible", side_effect=screen.get) as visible,
        patch.object(page, "_get_wait", return_value=WebDriverWait(page.driver, 1, 0.01)),
    ):
        page.wait_until_ready()
    cancel.click.assert_called_once_with()
    assert visible.call_args.args == (page.ADDRESS_BAR,)


def test_already_visible_toolbar_never_taps_a_close_button() -> None:
    page = SafariPage(MagicMock())
    close = MagicMock()
    screen = {page.ADDRESS_BAR: MagicMock(), page.CANCEL_EDITING: close}
    with (
        patch.object(page, "_dismiss_known_notice", return_value=False),
        patch.object(page, "_visible", side_effect=screen.get),
    ):
        page.wait_until_ready()
    close.click.assert_not_called()


def test_topics_card_still_visible_after_editing_is_answered_once() -> None:
    """A second tap on the card can put Safari back into editing mode."""
    page = SafariPage(MagicMock())
    decline = MagicMock()
    cancel = MagicMock()
    screen = {
        page.ICLOUD_TOPICS_TEXT: MagicMock(),
        page.ICLOUD_TOPICS_DECLINE: decline,
        page.ADDRESS_FIELD: MagicMock(),
        page.CANCEL_EDITING: cancel,
    }

    def reveal_toolbar() -> None:
        del screen[page.CANCEL_EDITING]
        del screen[page.ADDRESS_FIELD]
        screen[page.ADDRESS_BAR] = MagicMock()

    cancel.click.side_effect = reveal_toolbar
    with (
        patch("uiautomation.pages.safari.safari_page.answer_system_prompt", return_value=False),
        patch.object(page, "_visible", side_effect=screen.get),
        patch.object(page, "_get_wait", return_value=WebDriverWait(page.driver, 1, 0.01)),
    ):
        page.wait_until_ready()
    decline.click.assert_called_once_with()
    cancel.click.assert_called_once_with()
