"""Device-free checks for the test plans shipped with the Swift suite."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_swift_plans.py"
spec = importlib.util.spec_from_file_location("check_swift_plans", SCRIPT)
assert spec is not None and spec.loader is not None
plans = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plans)


def test_checked_in_plans_reference_real_tests():
    assert plans.validate_plans(ROOT / "swift") == {"Smoke": 10, "Journey": 16}


@pytest.mark.parametrize("issue", ["duplicate", "missing", "opt-in", "empty", "target", "all"])
def test_invalid_plans_are_rejected(tmp_path, issue):
    swift = tmp_path / "swift"
    for folder in ("TestPlans", "UIAutomationUITests", plans.PROJECT):
        shutil.copytree(ROOT / "swift" / folder, swift / folder)
    path = swift / "TestPlans" / ("All.xctestplan" if issue == "all" else "Journey.xctestplan")
    plan = json.loads(path.read_text())
    target = plan["testTargets"][0]
    if issue == "duplicate":
        target["selectedTests"].append(target["selectedTests"][0])
    elif issue == "missing":
        target["selectedTests"][0] = "MissingTests/testRenamed()"
    elif issue == "opt-in":
        target["selectedTests"][0] = "MapsTests/testDirectionsFromAppleParkLocation()"
    elif issue == "empty":
        target["selectedTests"] = []
    elif issue == "target":
        target["target"]["identifier"] = "stale"
    else:
        target["selectedTests"] = ["SettingsTests/testSettingsAppLaunches()"]
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError):
        plans.validate_plans(swift)


@pytest.mark.parametrize(
    "body",
    [
        "try RunOptions.requireDiagnostics()",
        "try launchApp()\n        try RunOptions.requireLifecycle()",
        "try launchApp()\n        try RunOptions.requireMapsNavigation()",
        "try launchApp()\n        try launchApp()",
    ],
)
def test_require_single_launch_after_opt_in(tmp_path: Path, body: str) -> None:
    source = tmp_path / "ExampleTests.swift"
    source.write_text(
        "final class ExampleTests: SystemAppTestCase {\n"
        f"    func testExample() throws {{\n        {body}\n    }}\n}}\n"
    )
    with pytest.raises(ValueError, match="launch"):
        plans.available_tests(tmp_path)
