"""Operation timings for the current pytest phase, including partial failures."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

import pytest

from uiautomation.drivers.ios_driver import SystemApps
from uiautomation.utils.app_launcher import AppLauncher

_current = ContextVar[dict[str, float] | None]("operations", default=None)


@contextmanager
def measure(name: str) -> Generator[None, None, None]:
    """Accumulate a fixed operation name without capturing arguments or device data."""
    operations = _current.get()
    if operations is None:
        yield
        return
    start = perf_counter()
    try:
        yield
    finally:
        operations[name] = operations.get(name, 0) + perf_counter() - start


@contextmanager
def record_operations() -> Generator[dict[str, float], None, None]:
    """Keep each test's measurements local, even inside nested pytest sessions."""
    operations: dict[str, float] = {}
    token = _current.set(operations)
    try:
        yield operations
    finally:
        _current.reset(token)


def launch_app(request: pytest.FixtureRequest, launcher: AppLauncher, app: SystemApps) -> None:
    """Start fresh and ensure teardown also runs after a failed launch."""

    def stop() -> None:
        with measure("terminate"):
            launcher.terminate(app)

    request.addfinalizer(stop)
    stop()
    with measure("launch"):
        launcher.launch(app)
