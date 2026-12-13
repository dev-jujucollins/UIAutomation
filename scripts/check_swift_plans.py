"""Check Xcode test plans and source references on hosts without Xcode."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT = "UIAutomationSwift.xcodeproj"
TARGET = "UIAutomationUITests"


def available_tests(root: Path) -> set[str]:
    """Index ordinary zero-argument tests in the project's one-class-per-file layout."""
    methods = set()
    for source in root.rglob("*Tests.swift"):
        text = source.read_text()
        suite = re.search(r"(?m)^final class (\w+Tests)\s*:\s*SystemAppTestCase\b", text)
        if not suite:
            raise ValueError(f"{source.name} has no SystemAppTestCase class")
        # Explicit opt-ins belong only to All. The compile step checks actual Swift syntax.
        for method in re.finditer(r"(?m)^    func (test\w+\(\))[^\n{]*\{", text):
            body = text[method.end() :].split("\n    }", 1)[0].split("\n    func ", 1)[0]
            guard = re.search(r"RunOptions\.require(Lifecycle|Diagnostics|MapsNavigation)\(", body)
            launch = "try launchApp()"
            test = f"{suite[1]}/{method[1]}"
            if body.count(launch) != 1:
                raise ValueError(f"{test} must launch the app exactly once")
            if guard and body.index(launch) < guard.start():
                raise ValueError(f"{test} must check its opt-in before launch")
            if not guard:
                methods.add(test)
    return methods


def validate_plans(swift: Path) -> dict[str, int]:
    """Check the scheme, bundle target and selected methods for both CLI presets."""
    scheme_path = swift / PROJECT / "xcshareddata" / "xcschemes" / f"{TARGET}.xcscheme"
    scheme = ET.parse(scheme_path)
    build = scheme.find(f".//BuildAction//BuildableReference[@BlueprintName='{TARGET}']")
    if build is None or build.get("ReferencedContainer") != f"container:{PROJECT}":
        raise ValueError(f"Missing build target for {TARGET}")
    expected = {
        "containerPath": f"container:{PROJECT}",
        "identifier": build.attrib["BlueprintIdentifier"],
        "name": TARGET,
    }
    references = {
        node.attrib["reference"]: node.get("default") == "YES"
        for node in scheme.findall(".//TestAction/TestPlans/TestPlanReference")
    }
    methods = available_tests(swift / TARGET)
    sizes = {}
    for plan in ("All", "Smoke", "Journey"):
        relative = f"TestPlans/{plan}.xctestplan"
        if references.get(f"container:{relative}") != (plan == "All"):
            raise ValueError(f"{plan} is missing or has the wrong default in {TARGET}.xcscheme")
        (target,) = json.loads((swift / relative).read_text())["testTargets"]
        if (
            target["target"] != expected
            or target.get("skippedTests")
            or target.get("enabled") is False
        ):
            raise ValueError(f"Check {plan}'s test target against {TARGET}.xcscheme")
        if plan == "All":
            if "selectedTests" in target:
                raise ValueError("All must run the full test target")
            continue
        selected = target["selectedTests"]
        if not isinstance(selected, list) or not selected or len(selected) != len(set(selected)):
            raise ValueError(f"{plan} needs a nonempty list of unique test methods")
        if missing := set(selected) - methods:
            raise ValueError(f"{plan} references missing or opt-in tests: {sorted(missing)}")
        sizes[plan] = len(selected)
    return sizes


if __name__ == "__main__":
    try:
        for name, count in validate_plans(Path(__file__).resolve().parents[1] / "swift").items():
            print(f"{name} selects {count} Swift tests")
    except (KeyError, OSError, TypeError, ValueError, ET.ParseError) as error:
        sys.exit(f"Invalid Xcode test plan: {error}")
