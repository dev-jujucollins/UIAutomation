"""Python email and attachment share Swift styling without forwarding pytest logs."""

import pytest

from uiautomation.utils import local_runner
from uiautomation.utils.html_report import MAX_EMBEDDED_SCREENSHOT_BYTES, format_duration

MAPS = "tests/integration/test_maps.py::TestRoutes::test_route_preview"
PNG = b"\x89PNG\r\n\x1a\n"


def phase(nodeid, when, outcome, **fields):
    return dict(nodeid=nodeid, phase=when, outcome=outcome, duration_seconds=1.5, **fields)


def test_all_prioritizes_apps_and_counts_each_case_once(tmp_path):
    first, second = MAPS + "[secret::token]", MAPS + "[private]"
    manifest = {
        "run_id": "today",
        "integration": True,
        "options": {"run_lifecycle": True},
        "target": {"device_name": "iPhone <Pro>", "platform_version": "27.3", "udid": "secret"},
        "environment": {"commit": "a1b2c3d4e5ffff", "working_tree_dirty": True},
        "finished_at": "2026-12-13T10:00:00+00:00",
        "summary": {"passed": 2, "failed": 1, "skipped": 1},
        "results": [
            phase("tests/unit/test_driver.py::test_start", "call", "passed"),
            phase(first, "setup", "passed"),
            phase(second, "call", "passed"),
            phase(first, "call", "passed"),
            phase(first, "teardown", "failed", note="ValueError", traceback="secret"),
            phase(
                "tests/integration/test_files.py::test_folder",
                "setup",
                "skipped",
                note="Requires --lifecycle on a named simulator.",
            ),
        ],
    }
    email, raw = local_runner._email_report(tmp_path, "all", 1, 185.4, manifest)
    assert raw
    report = raw.decode()
    for html in (email, report):
        assert "Python · All" in html and "iPhone &lt;Pro&gt; · iOS 27.3" in html
        assert "Finished 2026-12-13 10:00:00 UTC" in html and "Opt-ins: lifecycle" in html
        assert "Commit a1b2c3d4e5 (uncommitted changes)" in html
        assert "3m 05s" in html and "ValueError during teardown" in html
        assert "secret" not in html and "private" not in html and "<script" not in html
        assert "Xcode" not in html and "screenshots" not in html
    assert '<meta charset="utf-8">' in email and 'name="viewport"' in email
    assert "<style" not in email and "color:#c0352b" in email
    assert "<strong>2</strong> passed" in email and "<strong>1</strong> failed" in email
    assert "Maps › route preview (case 1)" in email
    assert "case 2" not in email and "case 2" in report
    assert "test_maps.py · 4.5s" in report and "1/2 passed" in report
    assert (
        report.index("Failures (1)") < report.index("Results by app") < report.index("Unit tests")
    )
    assert '<details class="card units">' in report
    assert "Skipped (1)" in report and "Requires --lifecycle" in report
    assert "<h3>Files</h3>" not in report and "Files ›" in report


def test_unit_results_expand_and_omit_device_placeholders(tmp_path):
    manifest = {
        "summary": {"passed": 1},
        "results": [phase("tests/unit/test_cli.py::test_run", "call", "passed")],
    }
    email, raw = local_runner._email_report(tmp_path, "unit", 0, 1.2, manifest)
    assert "PASSED" in email and "color:#12805c" in email
    assert "unknown device" not in email and "Opt-ins" not in email
    assert raw and b'<details class="card units" open>' in raw and b"Results by app" not in raw


def test_html_summary_limits_failures_but_report_keeps_every_test(tmp_path):
    manifest = {
        "summary": {"failed": 22},
        "results": [phase(f"{MAPS}_{i}", "setup", "failed") for i in range(22)],
        "simulator_problem": "Service <unavailable>",
    }
    email, raw = local_runner._email_report(tmp_path, "all", 1, 10, manifest)
    assert "Service &lt;unavailable&gt;" in email and "2 more failures" in email
    assert email.count("Failure during setup.") == 20
    assert raw and raw.count(b"Failure during setup.") == 22


@pytest.mark.parametrize("kind", ["small", "large", "outside", "budget", "too_big"])
def test_only_bounded_current_run_screenshots_reach_attachment(tmp_path, monkeypatch, kind):
    root = tmp_path / "current"
    root.mkdir()
    folder = (tmp_path if kind == "outside" else root) / "failed"
    folder.mkdir()
    (folder / "screen.png").write_bytes(
        PNG + b"x" * (MAX_EMBEDDED_SCREENSHOT_BYTES if kind == "large" else 25_000)
    )
    manifest = {
        "summary": {"failed": 1},
        "results": [phase(MAPS, "call", "failed", artifacts=[str(folder)])],
    }
    if kind in ("budget", "too_big"):
        monkeypatch.setattr(local_runner, "MAX_HTML_BYTES", 30_000 if kind == "budget" else 10)
    email, raw = local_runner._email_report(root, "all", 1, 60, manifest)
    assert "data:image" not in email
    if kind == "too_big":
        assert raw is None and "HTML attachment unavailable" in email
        assert (root / "report.html").is_file()
    else:
        assert raw and (b"data:image/png;base64" in raw) == (kind == "small")
        assert ("failure screenshots" in email) == (kind == "small")


@pytest.mark.parametrize(
    "code, status",
    [(2, "INTERRUPTED"), (3, "INTERNAL ERROR"), (5, "NO TESTS"), (130, "INTERRUPTED")],
)
def test_partial_run_uses_exit_status_without_final_totals(tmp_path, code, status):
    manifest = {"results": [phase(MAPS, "setup", "passed")]}
    email, raw = local_runner._email_report(tmp_path, "all", code, 2.5, manifest)
    assert raw is None and status in email
    assert "Final counts unavailable" in email and "0</strong> passed" not in email
    assert "attached report" not in email


def test_fast_unit_durations_remain_distinguishable():
    assert format_duration(0.0004) == "≤1 ms"
    assert format_duration(0.009) == "9 ms"
    assert format_duration(0.2) == "0.2s"


def test_missing_report_file_keeps_email_accurate(tmp_path):
    (tmp_path / "report.html").mkdir()
    manifest = {"summary": {"failed": 1}, "results": [phase(MAPS, "call", "failed")]}
    email, raw = local_runner._email_report(tmp_path, "all", 1, 5.5, manifest)
    assert not raw and "HTML attachment unavailable" in email
    assert "Maps › route preview" in email
