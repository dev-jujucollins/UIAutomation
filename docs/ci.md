# Continuous checks

## Pull requests and pushes

`.github/workflows/tests.yml` runs a Linux job for Python 3.12, the minimum
supported and development version. The job installs the locked, noneditable
package, checks Ruff formatting, lint and Pyright, and runs device-free unit tests
with branch coverage. The same job collects the integration suite alongside unit
tests, including diagnostics, to catch invalid imports and duplicate test names.
It checks the Xcode scheme, test target and selected Swift methods, including
duplicate, missing or opt-in methods in the Smoke and Journey plans.
Each workflow using Python refreshes and reinstalls the local `uiautomation`
wheel during setup. A reused environment can otherwise keep stale source files
when only the code changed. Dependency downloads still use the shared cache.
`UV_PYTHON` is set per matrix job so a version added later cannot be silently
switched to the checkout's `.python-version`.

For changes to `swift/`, the shared Safari fixtures or the build workflow itself,
`swift-build.yml` compiles the host app and UI tests on pull requests and pushes
to `main`. This uses [GitHub's hosted Xcode 27 image](https://github.com/actions/runner-images/issues/15397)
and a generic iOS Simulator destination. It checks the runner type before checkout
and needs neither signing credentials nor a booted simulator.

Each Linux run uploads `unit-python-<version>` for 14 days.

- `reports/unit.html` and `reports/unit.xml` (JUnit).
- `reports/coverage.xml` and `reports/coverage/index.html`.
- `artifacts/<run-id>/run.json` and any failure evidence.

Use the branch coverage report to identify untested failure paths. Device
behavior requires a simulator run.

## Dedicated simulator runner

Simulator workflows require a dedicated, always-on Mac registered with the repository.
Both accept only the default branch for manual and scheduled runs. Pull requests
run only the hosted checks above.

`.github/workflows/simulator-smoke.yml` supports manual dispatch and a nightly
schedule at 10:17 UTC. Nightly execution is disabled until the repository variable
`ENABLE_SIMULATOR_CI` is set to `true`; manual dispatch does not require that flag.
The workflow must be on the default branch for scheduled execution.

Provision a dedicated Apple Silicon Mac runner with these labels:

```text
self-hosted, macOS, ARM64, uiautomation, ios-27
```

Remove any old `xcode-27` label from this Mac. The build workflow uses that
label for the hosted image and will stop before checkout on a self-hosted runner.

Configure the runner before enabling the schedule:

1. Install and select Xcode 27, complete its first-launch setup, and install the
   latest iOS 27 simulator runtime. Ensure the runner account can run `xcodebuild` and
   `xcrun` without interactive prompts.
2. Install Node.js, Appium, and its XCUITest driver under the runner account.
   Keep their tested versions stable; the run manifest records installed versions.
   Appium must be on the runner service's `PATH`, which may differ from a terminal.
3. Create a simulator named `UIAutomation CI` using an available iPhone type
   and English UI. Both workflows select the newest iOS version with that exact
   name. To adopt a newer runtime, create a matching simulator there. Other
   simulators stay out of CI. For example, on a Mac with iOS 27.3 installed:

   ```bash
   xcrun simctl create "UIAutomation CI" \
     com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro \
     com.apple.CoreSimulator.SimRuntime.iOS-27-3
   ```

4. Give the runner an active macOS user session suitable for XCUITest and network
   access for Maps search. Keep the simulator dedicated to this workflow.
5. Dispatch `Simulator smoke` manually and inspect the results before enabling
   `ENABLE_SIMULATOR_CI=true`.

The workflow installs Python 3.12 and locked Python packages. Xcode builds and
runs the Swift Smoke plan on the selected simulator. The Appium environment
check runs even if the Swift step failed, followed by the Python smoke suite
when the check succeeds. Both suites use the same simulator sequentially.
The job has a 60-minute timeout and shares a concurrency group with journeys.
The job summary reports both suites, failing the check on missing results,
missing Swift plan entries or skipped smoke checks. Each Swift attempt writes to
its own folder under `artifacts/swift/` so an old result cannot hide a failed build.
The smoke plans exclude saved-data tests and navigation guidance.

Simulator reports and failure evidence upload for 14 days under
`simulator-smoke-<run-id>`. Download and extract the whole bundle; keeping
`reports/` beside `artifacts/` preserves HTML evidence links.

Self-hosted jobs execute checked-out code on that Mac. Restrict runner access to
trusted workflows and maintainers in repository settings. Protect the default
branch before enabling schedules.

## Run the same checks locally

```bash
uv sync --locked
uv run python scripts/check_swift_plans.py
uv run pytest --collect-only -q tests --run-integration --run-diagnostics -m integration
uv run pytest tests/unit --cov=uiautomation --cov-branch \
  --cov-report=term-missing --cov-report=xml:reports/coverage.xml \
  --cov-report=html:reports/coverage \
  --junitxml=reports/unit.xml --html=reports/unit.html --self-contained-html
```

On a Mac with Xcode 27, build the Swift suite without launching a simulator.

```bash
xcodebuild build-for-testing -project swift/UIAutomationSwift.xcodeproj \
  -scheme UIAutomationUITests -destination 'generic/platform=iOS Simulator' \
  CODE_SIGNING_ALLOWED=NO
```

## Weekly simulator journeys

`simulator-journeys.yml` runs Sundays at 10:47 UTC when `ENABLE_SIMULATOR_CI`
is enabled, using the same dedicated runner labels and `UIAutomation CI` simulator
as smoke tests. Both workflows share a concurrency group to prevent device overlap.
Scheduled runs select journeys excluding lifecycle and Maps navigation cases.
Manual dispatch offers separate `lifecycle` and `navigation` checkboxes, off by
default. Lifecycle covers Calendar, Contacts, Files, Photos and Reminders.
Use a disposable simulator for these cases. The navigation flag enables Maps
turn-by-turn guidance.
Journey artifacts remain available for 30 days. The workflow must be pushed to
GitHub and the dedicated runner connected before these checks can execute.
