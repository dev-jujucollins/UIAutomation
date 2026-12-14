# UIAutomation — Swift / XCUITest

A native Swift port of the Python/Appium device tests in `../tests/integration`. It drives
the same Apple system apps (Settings, Calendar, Contacts, Messages, Maps, Reminders,
Safari, Photos, Files) directly through XCUITest: no Appium server, Node, or
WebDriverAgent. The Python suite is unchanged and still runs on its own.

## Run

Requires Xcode 27+ and an iOS simulator. From this folder:

```bash
./run-tests.sh                           # everything that needs no opt-in
./run-tests.sh RemindersTests            # one app
./run-tests.sh MessagesTests/testMessagesHomeIsReady
./run-tests.sh --plan Smoke              # the 10 smoke checks
./run-tests.sh --plan Journey            # journeys, minus saved-data and Maps guidance
./run-tests.sh --device "iPhone 18 Pro" --os 27.2 SettingsTests
```

With UIAutomation or `uv` on your PATH, the script uses the same selection
as `uv run uiautomation devices`. Omitting `--os` chooses the newest matching
simulator, including installed betas. On an Xcode-only installation the script
uses Xcode's `OS=latest` with the requested model or iPhone 18 Pro.
Use `--os 27.2` to pin a runtime. In Swift, `--udid` selects an exact
simulator. In the Python device suite, `--udid` selects physical hardware.

`xcodebuild` boots the simulator without a window; run `open -a Simulator` first to
watch. Or open `UIAutomationSwift.xcodeproj` in Xcode, pick a test plan, and press Cmd+U.

### Reports and email

```bash
./run-tests.sh --plan Smoke --email-preview   # run.json, report.html, email preview
./run-tests.sh --plan Smoke --email           # ...and send it
uv run uiautomation swift --plan Smoke        # from the repo root: record without email
```

The CLI prints one line per test, grouped by app, and keeps xcodebuild's full output in
`xcodebuild.log` in the run folder (`--verbose` prints it as it runs).

The CLI reads Xcode's result bundle and writes `<run-id>/run.json` and
`report.html` in `artifacts/local-<id>/` at the repository root. Email and
preview runs also save `email.html` and `email.txt`. The Python and Swift
suites share the summary layout, sender setup, dashboard and run history.
See [reporting](../docs/reporting.md#swift-xcuitest-runs).

If simulator setup, process launch or result parsing fails, the CLI records
`infrastructure_error` and an empty result list. The report and email flag an error
even if the original process returned zero. The CLI preserves the process status,
so the smoke workflow checks the manifest against the selected plan too.

### Opt-in tests

| Flag | Enables | Python equivalent |
| --- | --- | --- |
| `--lifecycle` | Tests that save and delete their own data (reminder, contact, event, folder, photo) | `--run-lifecycle` |
| `--maps-navigation` | Maps turn-by-turn guidance from Apple Park | `--run-maps-navigation` |
| `--diagnostics` | Locator-health and accessibility-label checks | `--run-diagnostics` |

Each test calls `try launchApp()` after its opt-in guard. A disabled test reports
as skipped before opening the app or changing permissions. The plan validator
checks this order. Both `--lifecycle` and
`--maps-navigation` require an explicit `--device NAME` or simulator `--udid ID`
when using the CLI or script. Run `--lifecycle` only on a
disposable simulator: the Photos test leaves its deleted photo in the passcode-locked
Recently Deleted album.

```bash
# Only if you need a new simulator and have the iOS 27.3 runtime installed
xcrun simctl create "UIAutomation Swift Lifecycle" "iPhone 18 Pro" com.apple.CoreSimulator.SimRuntime.iOS-27-3
./run-tests.sh --device "UIAutomation Swift Lifecycle" --lifecycle
```

The script sets `TEST_RUNNER_UIAUTOMATION_RUN_*` from the switches and marks an
explicit simulator for XCUITest. See `UIAutomationUITests/Support/RunOptions.swift`.

## Layout

| Path | Contents |
| --- | --- |
| `project.yml` | [XcodeGen](https://github.com/yonaskolb/XcodeGen) spec; `xcodegen generate` rebuilds the `.xcodeproj` |
| `TestPlans/` | `All`, `Smoke`, `Journey` |
| `UIAutomationUITests/<App>/` | Page objects and tests for one app |
| `UIAutomationUITests/Support/` | Base test case, waits, system prompts, run options, fixture web server |
| `HostApp/` | The app XCUITest builds against; also imports the Photos test's photo |

After adding or renaming a Swift file, run `xcodegen generate`. Check test plan
references from the repository root with `uv run python scripts/check_swift_plans.py`.
The [CI guide](../docs/ci.md) covers the hosted build and scheduled device checks.

## How it maps to the Python suite

| Python | Swift |
| --- | --- |
| `BasePage` subclasses with locator tuples | `struct` page objects with `XCUIElement` properties |
| pytest fixtures (`reminders_home`, `calendar_draft`, …) | `launchApp()`, `didLaunch()` and helpers in each test class |
| `request.addfinalizer` | `addCleanup { }` on `SystemAppTestCase`, run newest first |
| `smoke` / `journey` markers | `Smoke` / `Journey` test plans |
| `@pytest.mark.parametrize` | One test method per case |
| `answer_system_prompt` | `SystemPrompts.answer(in:context:permission:)` |
| `mobile: deepLink` | `app.open(url)` |
| `simctl location` / `privacy reset` | `XCUIDevice.shared.location`, `app.resetAuthorizationStatus(for:)` |
| `simctl addmedia` | `HostAppHelper.importPhoto` (through the host app) |
| Local `http.server` for Safari pages | `FixtureSite`, serving the same `tests/integration/fixtures/site` files |
| Failure screenshot, page XML | An attached screenshot and accessibility hierarchy, plus Xcode's screen recording |
| Local `pytest.html` and shared email report | Local `.xcresult` bundle and shared email report |
| Unlabelled-control query | `performAccessibilityAudit(for: .sufficientElementDescription)` |

## Notes for maintainers

- **Idle waits.** XCUITest waits for an app to go idle around every event. Maps and an
  open Files context menu never report idle, which costs a minute per tap, so those page
  objects turn the waits off (`setIdleWaits`, `withoutIdleWaits` in `Support/Support.swift`)
  and wait for explicit state. This uses a private XCUITest option observed on Xcode 27.2;
  if a later Xcode drops it the helper does nothing and those tests get slow, not wrong.
- **`isVisible`, not `isHittable`.** `isHittable` and `frame` record a test failure for
  some off-screen or just-removed elements. `isVisible` checks existence and screen
  bounds first.
- **`appears(timeout:)`, not `waitForExistence`.** The built-in wait spends about a
  second even when the element is already there.
- **Simulator runtimes after a macOS update.** `run-tests.sh` first runs
  `uiautomation wait-for-simulators` (when `uv` is installed), so it waits while macOS
  re-mounts runtimes instead of failing mid-run. `UIAUTOMATION_SIMULATOR_WAIT=0` skips
  it; see [setup](../docs/setup.md#after-a-macos-or-xcode-update).
- **Photos import** asks for permission to add to the library on every run; the helper
  resets the answer first and taps Allow.

## Not ported

- **Physical-device Settings tests** (Wi-Fi, display, brightness, True Tone, Airplane
  Mode, search, Software Update) and Calendar's account-names test. They cannot be
  verified on a simulator.
- **Python-only tools** include Appium `doctor` checks, parallel worker
  simulators, `rerun`, crash-report collection, `--appearance` and `--content-size`.
  Xcode provides its own parallel testing and iteration settings.
