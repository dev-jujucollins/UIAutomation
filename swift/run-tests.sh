#!/bin/bash
# Run the Swift XCUITest suite on a simulator.
#
#   ./run-tests.sh                              every test that needs no opt-in
#   ./run-tests.sh calendar maps                those apps' tests (CalendarTests, MapsTests)
#   ./run-tests.sh RemindersTests               one test class
#   ./run-tests.sh MessagesTests/testMessagesHomeIsReady
#   ./run-tests.sh --plan Smoke                 a test plan (All, Smoke, Journey)
#   ./run-tests.sh --device Disposable --lifecycle ContactsTests
#   ./run-tests.sh --plan Smoke --email-preview write run.json, report.html and the email
#   ./run-tests.sh --plan Smoke --email         ...and send it (see ../docs/reporting.md)
#
# Options:
#   --device NAME        simulator name (default: preferred model on latest iOS)
#   --os VERSION         iOS version (default: newest available for the target)
#   --udid UDID          exact simulator, instead of --device/--os
#   --plan NAME          run a test plan instead of every test
#   --lifecycle          requires an explicit disposable simulator (--device or --udid)
#   --maps-navigation    requires an explicit simulator (--device or --udid)
#   --diagnostics        enable locator-health and accessibility-label diagnostics
#   --result-bundle PATH save the .xcresult bundle here (PATH must not exist yet)
#   --email, --email-preview, --email-config FILE, --artifacts-dir DIR
#                        hand the run to "uiautomation swift", which records it under
#                        ../artifacts, builds report.html, and emails or previews it
#   --                   pass the remaining arguments to xcodebuild unchanged
set -euo pipefail
cd "$(dirname "$0")"

# Reporting lives in the Python CLI, which calls back into this script for the run itself.
for argument in "$@"; do
  case "$argument" in
    --) break ;;
    --email|--email-preview)
      cd ..
      exec uv run uiautomation swift "$@" ;;
  esac
done

# "calendar" → CalendarTests, as in `uiautomation swift calendar`; other names pass through.
app_class() {
  case "$1" in
    settings|calendar|contacts|messages|maps|reminders|safari|photos|files)
      echo "$(tr '[:lower:]' '[:upper:]' <<< "${1:0:1}")${1:1}Tests" ;;
    *) echo "$1" ;;
  esac
}

device=""
os=""
udid=""
plan=""
bundle=""
selectors=()
extra=()
# An inherited flag must never opt an unrelated invocation into writing data.
unset TEST_RUNNER_UIAUTOMATION_RUN_LIFECYCLE TEST_RUNNER_UIAUTOMATION_RUN_MAPS_NAVIGATION
unset TEST_RUNNER_UIAUTOMATION_EXPLICIT_SIMULATOR TEST_RUNNER_UIAUTOMATION_RUN_DIAGNOSTICS

while [[ $# -gt 0 ]]; do
  case "$1" in
    --device) device="$2"; shift 2 ;;
    --os) os="$2"; shift 2 ;;
    --udid) udid="$2"; shift 2 ;;
    --plan) plan="$2"; shift 2 ;;
    --result-bundle) bundle="$2"; shift 2 ;;
    --lifecycle) export TEST_RUNNER_UIAUTOMATION_RUN_LIFECYCLE=1; shift ;;
    --maps-navigation) export TEST_RUNNER_UIAUTOMATION_RUN_MAPS_NAVIGATION=1; shift ;;
    --diagnostics) export TEST_RUNNER_UIAUTOMATION_RUN_DIAGNOSTICS=1; shift ;;
    --) shift; extra=("$@"); break ;;
    -*) echo "Unknown option: $1" >&2; exit 2 ;;
    *) selectors+=("-only-testing:UIAutomationUITests/$(app_class "$1")"); shift ;;
  esac
done

if [[ -n "${device//[[:space:]]/}" || -n "${udid//[[:space:]]/}" ]]; then
  export TEST_RUNNER_UIAUTOMATION_EXPLICIT_SIMULATOR=1
elif [[ -n "${TEST_RUNNER_UIAUTOMATION_RUN_LIFECYCLE:-}${TEST_RUNNER_UIAUTOMATION_RUN_MAPS_NAVIGATION:-}" ]]; then
  echo "Swift lifecycle and navigation require an explicit simulator (--device or --udid)" >&2
  exit 2
fi

# Keep explicit opt-in checks above auto-selection. An automatically chosen UDID
# must never authorize a lifecycle or navigation test.
if command -v uiautomation >/dev/null; then
  cli=(uiautomation)
elif command -v uv >/dev/null; then
  cli=(uv run --quiet uiautomation)
else
  cli=()
fi

target=()
if [[ -n "$udid" ]]; then
  target=(--udid "$udid")
elif [[ -n "$os" ]]; then
  target=(--os "$os")
fi
if [[ "${UIAUTOMATION_SIMULATOR_WAIT:-}" != "0" && ${#cli[@]} -gt 0 ]]; then
  (cd .. && "${cli[@]}" wait-for-simulators ${target[@]+"${target[@]}"}) || exit 1
fi

if [[ -z "$udid" && ${#cli[@]} -gt 0 ]]; then
  [[ -n "$device" ]] && target+=(--device "$device")
  udid=$(cd .. && "${cli[@]}" devices --udid-only ${target[@]+"${target[@]}"}) || exit 1
  [[ -n "$udid" ]] || { echo "No matching simulator" >&2; exit 1; }
fi
if [[ -n "$udid" ]]; then
  destination="platform=iOS Simulator,id=$udid"
else
  # Xcode-only installations have no Python selector.
  destination="platform=iOS Simulator,name=${device:-iPhone 18 Pro},OS=${os:-latest}"
fi

args=(test -project UIAutomationSwift.xcodeproj -scheme UIAutomationUITests
      -destination "$destination")
[[ -n "$plan" ]] && args+=(-testPlan "$plan")
[[ -n "$bundle" ]] && args+=(-resultBundlePath "$bundle")

exec xcodebuild "${args[@]}" ${selectors[@]+"${selectors[@]}"} ${extra[@]+"${extra[@]}"}
