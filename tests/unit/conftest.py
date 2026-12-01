"""Unit tests never wait on, or query, the Mac's real simulator service."""

import pytest

from uiautomation.utils.simulator_health import TIMEOUT_VARIABLE


@pytest.fixture(autouse=True)
def _no_simulator_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TIMEOUT_VARIABLE, "0")
