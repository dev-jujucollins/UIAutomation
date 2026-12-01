"""Runs wait out macOS re-mounting simulator runtimes and name the failures it causes."""

import pytest

from uiautomation.utils import simulator_health
from uiautomation.utils.simulator_health import (
    parse_elapsed,
    simulator_problem,
    wait_for_simulators,
)


@pytest.mark.parametrize(
    "text",
    [
        "Shutting down iOS 27.2 (24B8117) - iPhone 18 Pro because a path is on an unmounting volume.",
        "Failed to prepare device 'iPhone 18 Pro' for impending launch. (Underlying Error: "
        "The iOS 27.2 simulator runtime is not available. runtime path not found.)",
        "Failed to install or launch the test runner. (Underlying Error: Invalid device state. "
        "(Underlying Error: Mach error -308 - (ipc/mig) server died))",
    ],
)
def test_recognizes_simulator_service_failures(text: str) -> None:
    problem = simulator_problem(["XCTAssertTrue failed", text])
    assert problem is not None and "wait-for-simulators" in problem


def test_ordinary_failures_are_not_simulator_problems() -> None:
    assert (
        simulator_problem(['XCTAssertEqual failed: ("Back") is not equal to ("November")']) is None
    )
    assert simulator_problem([]) is None


@pytest.mark.parametrize(
    "value, seconds", [("00:07", 7), ("12:05", 725), ("01:02:03", 3723), ("2-00:00:10", 172810)]
)
def test_parses_ps_elapsed_time(value: str, seconds: int) -> None:
    assert parse_elapsed(value) == seconds


class FakeMac:
    """Scripted simulator state: one entry per poll."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, polls: list[dict], installed=("27.2", "27.3")
    ):
        self.polls = iter(polls)
        self.now = 0.0
        self.messages: list[str] = []
        state: dict = {}

        def available() -> set[str]:
            state.update(next(self.polls, state))
            return set(state.get("available", {"27.2", "27.3"}))

        monkeypatch.setattr(simulator_health, "available_ios_versions", available)
        monkeypatch.setattr(simulator_health, "installed_ios_versions", lambda: set(installed))
        monkeypatch.setattr(simulator_health, "service_uptime", lambda: state.get("uptime", 3600))
        monkeypatch.setattr(simulator_health, "remounting", lambda: state.get("remounting", False))

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def wait(self, version: str | None, timeout: float = 600) -> float:
        return wait_for_simulators(
            version,
            timeout=timeout,
            log=self.messages.append,
            clock=lambda: self.now,
            sleep=self.sleep,
        )


def test_settled_simulators_start_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = FakeMac(monkeypatch, [{}])
    assert mac.wait("27.2") == 0
    assert mac.messages == []


def test_waits_while_macos_remounts_runtimes(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = FakeMac(
        monkeypatch,
        [
            {"uptime": 5},
            {"uptime": 40, "remounting": True, "available": {"27.3"}},
            {"available": {"27.2", "27.3"}},
            {"remounting": False},
        ],
    )
    assert mac.wait("27.2") == 30
    assert "just started" in mac.messages[0]
    assert mac.messages[-1] == "Simulators ready after 30s."


def test_gives_up_with_a_clear_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = FakeMac(monkeypatch, [{"remounting": True}])
    with pytest.raises(RuntimeError, match="still not ready after 60s: macOS is re-mounting"):
        mac.wait(None, timeout=60)


def test_missing_runtime_fails_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = FakeMac(monkeypatch, [{}], installed=("27.3",))
    with pytest.raises(RuntimeError, match="iOS 27.2 simulator runtime is not installed"):
        mac.wait("27.2")
    assert mac.now == 0


def test_zero_timeout_skips_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = FakeMac(monkeypatch, [{"remounting": True}])
    assert mac.wait("27.2", timeout=0) == 0


def test_without_simctl_runs_are_not_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> set[str]:
        raise FileNotFoundError("xcrun")

    monkeypatch.setattr(simulator_health, "available_ios_versions", missing)
    monkeypatch.setattr(simulator_health, "installed_ios_versions", lambda: None)
    assert wait_for_simulators("27.2", timeout=60, clock=lambda: 0.0) == 0
