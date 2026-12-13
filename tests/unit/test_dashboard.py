"""Exercise the installed offline report generator against both manifest formats."""

import json
from pathlib import Path
from urllib.parse import unquote

import pytest

from uiautomation.cli import main
from uiautomation.dashboard import write_dashboard
from uiautomation.utils.run_history import format_history, summarize_history


def _run(
    root: Path, name: str, *, test: str = "tests/integration/test_maps.py::test_home", **kwargs
) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    data = {
        "run_id": name,
        "finished_at": "2026-12-01T00:00:00Z",
        "integration": True,
        "target": {"kind": "simulator", "platform_version": "27.2", "device_name": "iPhone"},
        "capabilities": {"secret": "SENSITIVE"},
        "results": [
            {
                "nodeid": test,
                "phase": "setup",
                "outcome": "passed",
                "duration_seconds": 2,
                "operation_seconds": {"launch": 1.5},
            },
            {"nodeid": test, "phase": "call", "outcome": "passed", "duration_seconds": 3},
            {
                "nodeid": test,
                "phase": "teardown",
                "outcome": "failed",
                "duration_seconds": 1,
                "artifacts": [str(directory / "error files")],
            },
        ],
        **kwargs,
    }
    (directory / "run.json").write_text(json.dumps(data))
    return directory


def _data(output: Path) -> list[dict]:
    page = output.read_text()
    assert "{{dashboard." not in page and "SENSITIVE" not in page
    return json.loads(page.split('id="data">', 1)[1].split("</script>", 1)[0])


def test_dashboard_groups_phases_links_only_local_evidence_and_escapes_data(tmp_path: Path) -> None:
    root = tmp_path / "data"
    name = "tests/integration/test_maps.py::test_example[</script><script>alert(1)</script>]"
    folder = _run(root, "alpha", test=name)
    evidence = folder / "error files"
    evidence.mkdir()
    (evidence / "screen.png").write_bytes(b"SENSITIVE")
    (tmp_path / "private.log").write_text("SENSITIVE")
    (evidence / "appium.log").symlink_to(tmp_path / "private.log")
    output = tmp_path / "out/index.html"
    assert main(["dashboard", "--artifacts-dir", str(root), "--output", str(output)]) == 0
    assert "</script><script>alert" not in output.read_text()
    (run,) = _data(output)
    (case,) = run["cases"]
    assert (case["app"], case["outcome"], case["seconds"], case["setup"]) == (
        "Maps",
        "failed",
        6,
        2,
    )
    assert case["operations"] == {"setup · launch": 1.5}
    assert case["phases"] == ["teardown"]
    assert case["test"] == name
    (link,) = case["links"].values()
    assert (output.parent / unquote(link)).resolve() == evidence / "screen.png"


def test_dashboard_window_excludes_unit_worker_unfinished_and_malformed_runs(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "unit", integration=False)
    _run(tmp_path, "old")
    _run(tmp_path, "worker", worker="gw1")
    _run(tmp_path, "unfinished", finished_at=None)
    _run(tmp_path, "duplicate", run_id="old")
    _run(tmp_path, "corrupt", results=[{}])
    _run(tmp_path, "mixed", test="tests/unit/test_calendar.py::test_probe")
    _run(
        tmp_path,
        "later",
        finished_at="2026-12-03T12:34:00Z",
        runner="xcuitest",
        test="swift::PhotosTests/testLibrary",
    )
    output = tmp_path / "index.html"
    assert write_dashboard(tmp_path, output) == 2
    assert write_dashboard(tmp_path, output, 1) == 1
    (run,) = _data(output)
    assert run["runner"] == "Swift" and run["cases"][0]["app"] == "Photos"


def test_swift_attachments_and_infrastructure_records(tmp_path: Path) -> None:
    folder = _run(
        tmp_path, "local-one/swift", runner="xcuitest", test="swift::CalendarTests/testHome"
    )
    (folder.parent / "report.html").touch()
    screenshots = folder / "screenshots"
    screenshots.mkdir()
    (screenshots / "test.png").touch()
    (screenshots / "manifest.json").write_text(
        json.dumps(
            [
                {
                    "testIdentifier": "CalendarTests/testHome()",
                    "attachments": [
                        {
                            "suggestedHumanReadableName": "Failure screenshot 1",
                            "exportedFileName": "test.png",
                        }
                    ],
                }
            ]
        )
    )
    _run(tmp_path, "z", runner="xcuitest", results=[], infrastructure_error="launch")
    output = tmp_path / "index.html"
    write_dashboard(tmp_path, output)
    swift, error = _data(output)
    assert swift["cases"][0]["links"]["Screenshot"].endswith("/test.png")
    assert swift["links"]["HTML report"] == "local-one/report.html"
    assert error["issue"] == "launch" and not error["cases"]
    history = summarize_history(tmp_path)
    assert len(history["tests"]) == 1
    assert "Infrastructure failure (xcuitest): launch" in format_history(history, 10)


def test_history_separates_display_variants(tmp_path: Path) -> None:
    _run(tmp_path, "one", options={"appearance": "light"})
    _run(tmp_path, "two", options={"appearance": "dark"})
    assert len(summarize_history(tmp_path)["tests"]) == 2


def test_empty_report_and_invalid_destinations(tmp_path: Path) -> None:
    output = tmp_path / "empty.html"
    assert write_dashboard(tmp_path, output) == 0
    assert _data(output) == []
    for args in (["--runs", "0"], ["--output", str(tmp_path / "run.json")]):
        with pytest.raises(SystemExit):
            main(["dashboard", "--artifacts-dir", str(tmp_path), *args])
    assert not (tmp_path / "run.json").exists()
