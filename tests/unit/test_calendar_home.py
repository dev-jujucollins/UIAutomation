"""Selected-date assertions reject wrong dates and incomplete labels."""

from datetime import date
from unittest.mock import MagicMock

import pytest

from uiautomation.pages.calendar import CalendarHomePage


@pytest.mark.parametrize(
    "label, expected",
    [
        ("Sunday – Sep 27, 2026", date(2026, 9, 27)),
        ("Monday, January 12, 2026", date(2026, 1, 12)),
        ("February 29, 2028", date(2028, 2, 29)),
    ],
)
def test_selected_date_parses_english_day_labels(label: str, expected: date) -> None:
    assert CalendarHomePage.parse_selected_date(label) == expected


@pytest.mark.parametrize("label", ["Today", "September", "February 29, 2026", ""])
def test_selected_date_rejects_incomplete_or_invalid_dates(label: str) -> None:
    with pytest.raises(ValueError):
        CalendarHomePage.parse_selected_date(label)


def test_visible_today_control_does_not_imply_today_is_selected() -> None:
    page = CalendarHomePage(MagicMock())
    page.driver.execute_script.return_value = "2026-09-27"
    page.get_attribute = MagicMock(return_value="Monday – Sep 28, 2026")
    assert not page.is_today_selected()
    page.get_attribute.return_value = "Sunday – Sep 27, 2026"
    assert page.is_today_selected()


def test_missing_date_label_fails_instead_of_claiming_today() -> None:
    page = CalendarHomePage(MagicMock())
    page.get_attribute = MagicMock(return_value=None)
    with pytest.raises(ValueError, match="no date label"):
        page.get_selected_date()


@pytest.mark.parametrize(
    "day, title, expected",
    [
        ("Today, Saturday, November 28", "November 2026", date(2026, 11, 28)),
        ("Saturday, November 21", "November 2026", date(2026, 11, 21)),
        ("Thursday, January 1", "December 2026", date(2027, 1, 1)),
        ("Wednesday, December 31", "January 2027", date(2026, 12, 31)),
    ],
)
def test_day_strip_date_takes_year_from_month_title(day: str, title: str, expected: date) -> None:
    assert CalendarHomePage.parse_day_strip_date(day, title) == expected


@pytest.mark.parametrize("title", ["Calendar", "November", "Smarch 2026"])
def test_day_strip_date_rejects_unknown_titles(title: str) -> None:
    with pytest.raises(ValueError, match="month title"):
        CalendarHomePage.parse_day_strip_date("Saturday, November 28", title)


def _element(name: str, visible: bool = True) -> MagicMock:
    element = MagicMock()
    element.get_attribute.return_value = name
    element.is_displayed.return_value = visible
    return element


def _strip_page(days: list[MagicMock], titles: list[MagicMock]) -> CalendarHomePage:
    """iOS 27.3: no current-day label, so the day strip and month title are read."""
    page = CalendarHomePage(MagicMock())
    found = {page.SELECTED_DAY: days, page.MONTH_TITLE: titles}
    page.driver.find_elements.side_effect = lambda by, value: found.get((by, value), [])
    return page


def test_selected_date_falls_back_to_day_strip_without_current_day_label() -> None:
    page = _strip_page(
        [
            _element("Saturday, November 21", visible=False),
            _element("Today, Saturday, November 28"),
        ],
        [_element("November 2026")],
    )
    assert page.get_selected_date() == date(2026, 11, 28)
    assert page.get_current_month() == "November"


@pytest.mark.parametrize(
    "days, titles, message",
    [
        ([], [_element("November 2026")], "no selected day"),
        ([_element("Saturday, November 28")], [], "no month title"),
    ],
)
def test_day_strip_fallback_fails_without_its_elements(
    days: list[MagicMock], titles: list[MagicMock], message: str
) -> None:
    page = _strip_page(days, titles)
    with pytest.raises(ValueError, match=message):
        page.get_selected_date()
    assert page.get_current_month() is None
