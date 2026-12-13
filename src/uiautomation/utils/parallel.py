"""Per-slot resources so several simulator sessions can run at once without sharing."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from uiautomation.utils.simulator_control import reserve_simulator_pool

# Serial runs keep Appium's defaults (4723, 8100, 9100); slots start above them.
_APPIUM_BASE = 4730
_WDA_BASE = 8110
_MJPEG_BASE = 9110


def reserve_simulators(config: pytest.Config) -> None:
    """Reserve this Mac user's simulator pool until pytest has torn down every worker.

    The controller owns the lock. A second checkout has different build files, but
    uses the same simulator names and ports. Keep the lock file in place so all
    contenders open the same inode, even when a previous controller crashed.
    """
    try:
        lock = reserve_simulator_pool()
    except OSError as error:
        raise pytest.UsageError(str(error)) from error
    config.add_cleanup(lock.close)


@dataclass(frozen=True)
class Slot:
    """Ports owned by one parallel session; ``index`` also names its worker simulator."""

    index: int

    @property
    def appium_url(self) -> str:
        return f"http://localhost:{_APPIUM_BASE + self.index}"

    @property
    def wda_port(self) -> int:
        return _WDA_BASE + self.index

    @property
    def mjpeg_port(self) -> int:
        return _MJPEG_BASE + self.index


def worker_slot(config: pytest.Config) -> Slot | None:
    """The xdist worker's slot (``gw2`` -> 2), or None in a serial run or the controller."""
    workerinput = getattr(config, "workerinput", None)
    if not workerinput:
        return None
    return Slot(int(str(workerinput["workerid"]).removeprefix("gw")))
