"""Best-effort failure evidence, independent of screenshot fixtures."""

import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import pytest
from appium.webdriver.webdriver import WebDriver

from uiautomation.utils.crash_reports import collect_simulator_crashes

# pytest-timeout ends a test by raising pytest's Failed from a signal handler, and its
# timer is still running while failure evidence is captured. Failed is a BaseException,
# so `except Exception` misses it, and escaping a report hook it aborts the whole session.
TestTimeout = pytest.fail.Exception


def artifact_links(destination: Path, report_path: Path) -> list[tuple[str, str]]:
    """Build relocatable links when the HTML and artifact folder move together."""
    return [
        (file.name, quote(Path(os.path.relpath(file, report_path.parent)).as_posix()))
        for file in sorted(destination.iterdir())
        if file.is_file()
    ]


def _capture_device_state(driver: WebDriver, destination: Path, errors: list[str]) -> None:
    """Save a screenshot and the page source; either failing leaves the other to run."""
    try:
        if not driver.save_screenshot(str(destination / "screen.png")):
            errors.append("Screenshot command returned false")
    except Exception as error:
        errors.append(f"Screenshot: {error}")
    try:
        (destination / "page.xml").write_text(driver.page_source, encoding="utf-8")
    except Exception as error:
        errors.append(f"Page source: {error}")


def capture_failure(
    root: Path,
    nodeid: str,
    phase: str,
    driver: WebDriver | None,
    log_path: Path | None,
    failure: str,
    simulator_crash: tuple[str, str, float] | None = None,
) -> Path:
    """Save independent artifacts so one failed capture cannot suppress others."""
    name = re.sub(r"[^\w.-]", "_", nodeid)[-100:]
    destination = root / f"{name}-{phase}-{uuid4().hex[:12]}"
    destination.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    if driver is not None:
        try:
            _capture_device_state(driver, destination, errors)
        except TestTimeout:
            # The device stopped answering. Skip its remaining calls, which would hang with
            # no timer left to stop them, and still save the local evidence below.
            errors.append("Device capture interrupted by the test timeout")
    else:
        errors.append("No active driver available")
    try:
        if log_path is not None and log_path.is_file():
            shutil.copyfile(log_path, destination / "appium.log")
        else:
            errors.append("Appium log unavailable (external servers require local logs)")
    except Exception as error:
        errors.append(f"Appium log: {error}")
    if simulator_crash is not None:
        try:
            errors.extend(collect_simulator_crashes(destination, *simulator_crash))
        except (OSError, ValueError) as error:
            errors.append(f"Crash reports: {type(error).__name__}")
    (destination / "failure.json").write_text(
        json.dumps(
            {"nodeid": nodeid, "phase": phase, "failure": failure, "capture_errors": errors},
            indent=2,
        ),
        encoding="utf-8",
    )
    return destination
