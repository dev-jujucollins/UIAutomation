"""Comparing runtimes uses the newest result per test and snapshot per screen."""

import json
from collections import Counter
from pathlib import Path

from uiautomation import cli
from uiautomation.utils.run_compare import (
    combined_outcomes,
    compare_runtimes,
    format_comparison,
    has_regressions,
    load_runtime,
)

SETTINGS = "tests/integration/test_settings.py::test_settings_app_launches"
MAPS = "tests/integration/test_maps.py::test_search_repeatability"
FILES = "tests/integration/test_files.py::test_files_browser_is_ready"
PHOTOS = "tests/integration/test_photos.py::test_photos_library_is_ready"
SAFARI = "tests/integration/test_safari.py::test_safari_is_ready"
NEW = "tests/integration/test_new.py::test_new_feature"


def _run(
    root: Path,
    name: str,
    runtime: str,
    finished: str | None,
    outcomes: dict[str, str],
    screens: dict[str, dict[str, int]] | None = None,
    device: str = "iPhone 18 Pro",
    worker: str | None = None,
) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    results = []
    for nodeid, outcome in outcomes.items():
        if outcome == "setup-skipped":
            results.append({"nodeid": nodeid, "phase": "setup", "outcome": "skipped"})
            continue
        results += [
            {"nodeid": nodeid, "phase": "setup", "outcome": "passed"},
            {"nodeid": nodeid, "phase": "call", "outcome": outcome},
            {"nodeid": nodeid, "phase": "teardown", "outcome": "passed"},
        ]
    manifest = {
        "run_id": name,
        "started_at": "2026-11-28T00:00:00+00:00",
        "finished_at": finished,
        "worker": worker,
        "target": {"kind": "simulator", "device_name": device, "platform_version": runtime},
        "results": [dict(result, duration_seconds=1.0, artifacts=[]) for result in results],
    }
    (folder / "run.json").write_text(json.dumps(manifest))
    for screen, elements in (screens or {}).items():
        (folder / "snapshots").mkdir(exist_ok=True)
        (folder / "snapshots" / f"{screen}.json").write_text(
            json.dumps({"schema_version": 1, "screen": screen, "elements": elements})
        )


def _history(root: Path) -> None:
    # 27.2: Maps failed first, then passed in a newer run, which is the one used.
    _run(
        root,
        "a",
        "27.2",
        "2026-11-28T01:00:00+00:00",
        {SETTINGS: "passed", MAPS: "failed", FILES: "failed", PHOTOS: "failed", SAFARI: "passed"},
        {
            "settings-home": {"Button: General": 1, "Button: Wi-Fi": 1},
            "maps-home": {"Button: Search": 1},
        },
    )
    _run(root, "b", "27.2", "2026-11-28T02:00:00+00:00", {MAPS: "passed"})
    # 27.3
    _run(
        root,
        "c",
        "27.3",
        "2026-11-28T03:00:00+00:00",
        {
            SETTINGS: "failed",
            MAPS: "passed",
            FILES: "passed",
            PHOTOS: "failed",
            SAFARI: "setup-skipped",
            NEW: "passed",
        },
        {
            "settings-home": {"Button: General": 1, "Button: Apple Intelligence": 1},
            "files-browser": {"Button: Browse": 1},
        },
    )
    # Ignored: unfinished, another runtime, another device.
    _run(root, "d", "27.3", None, {MAPS: "failed"})
    _run(root, "e", "27.1", "2026-11-28T04:00:00+00:00", {MAPS: "failed"})
    _run(root, "f", "27.3", "2026-11-28T05:00:00+00:00", {FILES: "failed"}, device="iPhone Air")


def test_outcomes_follow_the_run_report_rule() -> None:
    results = [
        {"nodeid": "a", "phase": "setup", "outcome": "passed"},
        {"nodeid": "a", "phase": "call", "outcome": "passed"},
        {"nodeid": "a", "phase": "teardown", "outcome": "failed"},
        {"nodeid": "b", "phase": "setup", "outcome": "skipped"},
        {"nodeid": "c", "phase": "setup", "outcome": "passed"},
        {"nodeid": "c", "phase": "call", "outcome": "passed"},
    ]
    assert combined_outcomes(results) == {"a": "failed", "b": "skipped", "c": "passed"}


def test_comparison_sorts_every_test_into_one_change(tmp_path: Path) -> None:
    _history(tmp_path)
    report = compare_runtimes(tmp_path, "27.2", "27.3", device="iPhone 18 Pro")
    assert report["tests"] == {
        "regressed": [SETTINGS],
        "fixed": [FILES],
        "still_failing": [PHOTOS],
        "newly_skipped": [SAFARI],
        "failed_after_skip": [],
        "passed_after_skip": [],
        "only_before": [],
        "only_after": [NEW],
    }
    # Maps: failed in the older 27.2 run, but the newest 27.2 result is a pass.
    assert report["unchanged_tests"] == 1
    assert report["before"]["runs"] == 2 and report["after"]["runs"] == 1
    assert has_regressions(report)


def test_screens_report_added_and_removed_elements(tmp_path: Path) -> None:
    _history(tmp_path)
    report = compare_runtimes(tmp_path, "27.2", "27.3", device="iPhone 18 Pro")
    assert report["screens"] == {
        "settings-home": {
            "added": {"Button: Apple Intelligence": 1},
            "removed": {"Button: Wi-Fi": 1},
        }
    }
    assert report["screens_only_before"] == ["maps-home"]
    assert report["screens_only_after"] == ["files-browser"]


def test_newest_snapshot_wins_and_workers_contribute_snapshots(tmp_path: Path) -> None:
    _run(
        tmp_path, "old", "27.3", "2026-11-28T01:00:00+00:00", {}, {"maps-home": {"Button: Old": 1}}
    )
    _run(
        tmp_path,
        "worker",
        "27.3",
        "2026-11-28T02:00:00+00:00",
        {MAPS: "failed"},
        {"maps-home": {"Button: New": 1}},
        worker="gw0",
    )
    side = load_runtime(tmp_path, "27.3")
    assert side.screens["maps-home"][1] == Counter({"Button: New": 1})
    # Worker manifests are partial; their results come through the controller's manifest.
    assert side.tests == {} and side.runs == 1


def test_unreadable_manifests_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "run.json").write_text("{not json")
    _run(tmp_path, "ok", "27.2", "2026-11-28T01:00:00+00:00", {SETTINGS: "passed"})
    assert load_runtime(tmp_path, "27.2").tests[SETTINGS][1] == "passed"


def test_text_report_leads_with_regressions_and_lists_ui_changes(tmp_path: Path) -> None:
    _history(tmp_path)
    text = format_comparison(compare_runtimes(tmp_path, "27.2", "27.3", "iPhone 18 Pro"))
    assert text.splitlines()[0] == "iOS 27.2 → iOS 27.3 on iPhone 18 Pro"
    assert text.index("Regressed") < text.index("Fixed") < text.index("Only run on 27.3")
    assert "    + Button: Apple Intelligence" in text and "    - Button: Wi-Fi" in text
    assert "Only captured on 27.2: maps-home" in text


def test_missing_runtime_is_reported_not_silently_empty(tmp_path: Path) -> None:
    _history(tmp_path)
    text = format_comparison(compare_runtimes(tmp_path, "27.2", "28.0"))
    assert "No runs found for iOS 28.0." in text


def test_cli_exits_1_only_on_regressions(tmp_path: Path, capsys) -> None:
    _history(tmp_path)
    args = ["compare", "--artifacts-dir", str(tmp_path), "--device", "iPhone 18 Pro"]
    assert cli.main([*args, "--from", "27.2", "--to", "27.3"]) == 1
    assert "Regressed" in capsys.readouterr().out
    # Reversed, Settings is a fix rather than a regression, and Files regresses.
    assert cli.main([*args, "--from", "27.3", "--to", "27.2", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["tests"]["regressed"] == [FILES]
    _run(tmp_path, "g", "27.4", "2026-11-28T06:00:00+00:00", {SETTINGS: "passed"})
    assert cli.main([*args, "--from", "27.2", "--to", "27.4"]) == 0


def test_all_nine_transitions_keep_new_results_visible(tmp_path: Path) -> None:
    states = ("passed", "skipped", "failed")
    cases = {f"{a}-{b}": (a, b) for a in states for b in states}
    for index, version in enumerate(("1", "2")):
        _run(tmp_path, version, version, "done", {k: v[index] for k, v in cases.items()})
    report = compare_runtimes(tmp_path, "1", "2")
    assert report["unchanged_tests"] == 2
    assert report["tests"]["failed_after_skip"] == ["skipped-failed"]
    assert report["tests"]["passed_after_skip"] == ["skipped-passed"]
    assert sum(map(len, report["tests"].values())) == 7
    assert "Failed after being skipped" in format_comparison(report)


def test_partial_snapshots_and_setup_errors_are_excluded(tmp_path: Path) -> None:
    _run(tmp_path, "partial", "1", None, {}, {"home": {"Old": 1}})
    _run(tmp_path, "infra", "1", "done", {})
    path = tmp_path / "infra/run.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "infrastructure_error": "launch"}))
    side = load_runtime(tmp_path, "1")
    assert side.runs == 0
    assert not side.screens
