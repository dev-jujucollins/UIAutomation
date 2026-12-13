# Setup and environment diagnostics

Unit tests need only Python 3.12+ and uv. Local iOS integration tests additionally
need macOS, Xcode 27+, an installed iOS simulator runtime, Node.js, Appium, and the
XCUITest driver. Install Python dependencies from the checkout:

```bash
uv sync
uv run pytest
```

For device testing, install Appium and its iOS driver:

```bash
npm install -g appium
appium driver install xcuitest
```

Install simulator runtimes in Xcode Settings and create simulators in Device Hub or
with `simctl`. The framework boots existing simulators; it does not create them or
download Xcode, runtimes, Appium, or drivers. Any iPhone simulator on iOS 27 works (flows
were last verified on iOS 27.2);
the [Maps](maps-testing.md), [Messages](messages-testing.md), and
[lifecycle](lifecycle-testing.md) guides describe optional dedicated simulators.

## Choose a simulator

```bash
uv run uiautomation devices
uv run uiautomation devices --device "iPhone Air" --json
```

Lists available iPhone simulators by runtime, marks the one a run would use, and says why.
With no flags, the newest available iOS runtime with a standard iPhone wins,
including betas. iPhone 18 Pro is preferred on that runtime. A booted older
simulator does not take precedence. Use `--device "iPhone 18 Pro"` to follow
that model or `--os 27.2` to target a specific version. Pytest accepts the
equivalent `--device-name` and `--platform-version` options. `devices` exits 1
when no simulator matches. Explicitly named workers and custom devices remain
available. The selector does not install runtimes or create a missing target.

## Run in dark mode or at a large text size

```bash
uv run uiautomation smoke --appearance dark
uv run uiautomation smoke --content-size accessibility-extra-extra-extra-large
uv run uiautomation smoke --appearance dark --content-size extra-extra-extra-large
```

`--appearance` (`light`, `dark`) and `--content-size` (the 12 Dynamic Type categories,
`extra-small` … `accessibility-extra-extra-extra-large`) change the simulator with
`simctl ui` once the session starts, and restore the original values when it ends, even if
the run fails. They are recorded in `run.json`, so `uiautomation rerun` repeats them, and
work with `-n` (each worker sets and restores its own simulator). Physical devices are
rejected: `simctl` cannot change them.

Large text moves content below the fold, where it is absent from the accessibility tree.
Page objects that read lower rows scroll to them first (for example
`RemindersHomePage` swipes its lists table to reach My Lists).

## Run simulator tests in parallel

Use an HTTP or HTTPS Appium URL with `localhost` or `127.0.0.1` as the host,
such as `http://localhost:4723`. The framework controls simulators on this Mac with
`simctl`. A remote Appium endpoint requires a physical device and `--udid`.

Serial pytest, the xdist controller and `uiautomation swift` share a per-user
lock at `~/Library/Caches/UIAutomation/simulators.lock` across checkouts.
A second simulator run stops before device setup. Use `-n` inside one pytest run
for parallel work. Closing the lock releases it, so leave the file in place.
Direct Xcode runs and standalone `swift/run-tests.sh` invocations without
reporting bypass this lock. Run those separately.

Stale WebDriverAgent cleanup checks the build directory for this checkout.
Device-specific cleanup also requires an exact match on the simulator UDID.

```bash
uv run uiautomation all -n 2
uv run uiautomation smoke -n 2 --device "iPhone 18 Pro Max"
```

Each pytest-xdist worker gets its own simulator, Appium server, and WebDriverAgent copy:

- **Simulator:** `UIAutomation Worker <n> – <model> <iOS>`, created the first time with
  the same model and runtime as the run's target (`uiautomation devices` shows it). Workers
  stay booted between runs like the main simulator; a rebooted worker's first session
  takes ~90 s instead of ~30 s. Each uses ~350 MB of disk and 1-2 GB of RAM while booted.
  Shut them down or `xcrun simctl delete` them when finished; a worker that cannot boot
  is deleted and recreated automatically.
- **Ports:** worker `n` uses Appium `4730+n`, WebDriverAgent `8110+n`, and MJPEG `9110+n`,
  so workers never collide with each other or with a serial run on the defaults.
- **WebDriverAgent:** one build, cloned per worker with APFS copy-on-write
  (`artifacts/wda-derived-data-slot<n>`); concurrent `xcodebuild` runs sharing one folder
  stall.
- **Setup order:** before any test timer starts, workers build WebDriverAgent (one at a
  time, under a lock), boot their simulator, and reset app state (also one at a time:
  simultaneous `simctl` calls can hang CoreSimulator). The first test to start a session
  gets 300 s extra for the first WebDriverAgent launch on a new simulator.
- **Scheduling:** parallel device runs use `--dist worksteal`, so an idle worker takes
  queued tests from a busy one. With the default `load`, one worker could receive every
  device test while the other finished the unit tests and idled.

On an 8-core, 16 GB Mac, `uiautomation all` took 7.6 min with `-n 2` against 11-12 min
serially. A first run with new workers adds about 3 minutes. More workers than CPU and memory
allow slow every test down; start with 2.

Parallel runs refuse physical devices (`--udid`), remote Appium servers, and
`--run-lifecycle` / `--run-maps-navigation`, which own data or guidance on one named
simulator.

## Check a machine before running iOS tests

```bash
uv run uiautomation doctor
uv run uiautomation doctor --device "iPhone 18 Pro"
uv run uiautomation doctor --headless-simulator --json
```

The default doctor inspects the host without booting, creating, resetting, or
shutting down simulators, starting Appium, or installing dependencies. It reports:

- Host and Python version, Node.js version, selected Xcode version and path.
- Device Hub availability, with `DEVELOPER_DIR` respected when set.
- Available iPhone simulators, including runtime, state, and UDID.
- The simulator selected by the same preference and exact-filter rules as pytest.
- Unusable simulator runtimes, and whether macOS is re-mounting runtimes right now.
- Appium and installed XCUITest driver versions.
- The server's `/status` response, requiring an explicit `value.ready: true`.

Normal commands have a 30-second limit; server requests have a 3-second timeout.
The command exits `1` when a required check fails and `0` otherwise. JSON output
contains `ok`, `checks`, `simulators`, and `selected_simulator`. Individual checks
have a `pass`, `warn`, or `fail` status, a detail, and optional next-step guidance.
Passing preflight does not prove app locators or WebDriverAgent work: run the smoke
suite to verify the entire toolchain.

An absent local server is a warning because the test framework normally starts
Appium automatically. To require an already running server, including a custom
base path:

```bash
uv run uiautomation doctor --appium-server http://localhost:4723/wd/hub --require-server
```

An unavailable remote endpoint always fails. The doctor still inspects **this
Mac's** local simulator setup; it cannot certify the remote host or physical
device signing, pairing, trust, or provisioning.

## Optional upstream XCUITest doctor

```bash
uv run uiautomation doctor --run-driver-doctor
```

This explicitly opts into `appium driver doctor xcuitest`, bounded to 60 seconds.
It is separate from the read-only defaults because the upstream doctor can apply
automatic fixes and recent XCUITest drivers may start a device tunnel while
checking optional dependencies. A skipped upstream doctor is reported as a
warning. Required upstream failures fail the overall report; optional upstream
recommendations do not necessarily prevent this project's simulator tests.

## What a device run changes

One Appium driver session is reused per pytest run (per worker with `-n`; see
[parallel runs](#run-simulator-tests-in-parallel)). App fixtures establish each test's starting
state and register termination cleanup before launching the app.

For simulator runs, the framework:

- Finds an existing target and boots it if needed.
- Opens Device Hub from `DEVELOPER_DIR` or the Xcode selected by `xcode-select`.
  `--headless-simulator` skips that window. Appium receives `isHeadless` to match:
  windowed runs reuse the open Device Hub, while headless mode would make Appium quit
  Device Hub and reboot the simulator without a window.
- Starts local Appium if the configured local server is unavailable. An existing
  server is reused and supplies its own installed drivers.
- By default, terminates Settings/Calendar and resets their privacy permissions
  once per session. This does not erase app data.

Per-app cleanup has additional rules:

- Settings Wi-Fi mutation fixtures restore the initial radio state.
  The brightness mutation case verifies the changed slider reading and restores
  its original value; invalid readings fail instead of returning a fallback.
- Messages clears only the test-owned compose draft before cancellation; existing
  conversation drafts are preserved.
- Maps sets the selected simulator's location to Apple Park before each test,
  handles location prompts, dismisses owned cards, terminates Maps, and clears
  the simulated location and authorization on teardown. Searches can remain in Recents.

`--skip-simulator-state-reset` or `--no-reset` skips the session-level Settings/Calendar
reset. Neither disables app fixture cleanup or Maps' per-test permission resets.
`--restart-simulator` takes effect only when session-level reset is enabled.

Setup subprocesses have bounded timeouts. Pytest defaults to 120 seconds per test.
Simulator runs against a local Appium build WebDriverAgent into
`artifacts/wda-derived-data` after collection and before the first test, so the build
(up to 10 minutes on a first run) is not charged to any test's timeout. The build records
the WebDriverAgent and Xcode versions that produced it and is rebuilt when either changes;
`uiautomation doctor` reports whether it is current. Physical devices,
including those on remote Appium, still build WebDriverAgent during session
start and may need `--timeout=600`.

## Resolve common failures

- **Xcode missing, too old, or wrong selection:** Install Xcode 27+ and select it
  in Xcode Settings > Locations. Open Xcode once to complete first-launch setup.
  `DEVELOPER_DIR`, if set, overrides the system selection.
- **Device Hub missing:** Select the complete Xcode installation. Use
  `--headless-simulator` for both doctor and pytest when a GUI is unnecessary.
- **No matching simulator:** Install the runtime in Xcode Settings, then create
  an iPhone in Device Hub. Match the exact name and runtime listed by the doctor.
- **CoreSimulator inaccessible:** Run diagnostics from a terminal allowed to
  access the local simulator service. A sandbox access error does not establish
  that the runtime is broken.
- **Appium missing:** Run `npm install -g appium` with a supported Node.js version.
- **XCUITest missing:** Run `appium driver install xcuitest`. Ensure Appium can
  access its configured `APPIUM_HOME` (normally `~/.appium`).
- **Server not ready:** Check its host, port, base path, and server logs. A generic
  HTTP 200 page is insufficient; it must return Appium's readiness payload.
- **Runs fail after a macOS or Xcode update:** see the next section.

## After a macOS or Xcode update

The first time anything uses a simulator after a macOS update, macOS re-mounts its
simulator runtimes. While it does, CoreSimulator shuts down booted simulators ("a path
is on an unmounting volume") and briefly reports runtimes as unavailable ("The iOS 27.2
simulator runtime is not available"), so a run started then fails part-way through.
On December 1, 2026 this took about ten minutes after the first run started.

Both suites wait for it before starting: simulator runs (`uiautomation run`, direct
pytest with `--run-integration`, `uiautomation swift` and `swift/run-tests.sh`) hold
until the runtime is available and macOS has logged no runtime mounting for a minute.
That check takes about two seconds when nothing is happening. To wait by hand:

```bash
uv run uiautomation wait-for-simulators --os 27.2
```

`UIAUTOMATION_SIMULATOR_WAIT` sets the longest wait in seconds (default 600); `0`
turns it off. A run that still hits one of these errors names it as a simulator
problem in `run.json` (`simulator_problem`), the email and the Swift report.

Unusable runtimes make the re-mount slower, because macOS retries them. `uiautomation
doctor` lists them; delete them with `xcrun simctl runtime delete <identifier>`.

## Observed host configuration

The following versions were inspected on November 4, 2026. These are an
observed configuration, not a compatibility guarantee for every dependency
combination or every iOS app flow:

| Component | Observed version |
| --- | --- |
| macOS | 27.2, Apple Silicon |
| Python | 3.12.12 |
| uv | 0.13.7 |
| Xcode | 27.2, build 27B52 |
| Node.js | 26.13.0 |
| Appium | 3.9.0 |
| XCUITest driver | 12.22.7 |
| Tested simulator | iPhone 18 Pro, iOS 27.2 |

On November 2, 2026, with the same Xcode and XCUITest driver, smoke, journeys,
diagnostics, all five lifecycle tests, and Maps guidance passed on that simulator.
iOS 27.0 simulators are no longer required.

The selected developer directory was `/Applications/Xcode.app/Contents/Developer`.
Use the following preflight and smoke run to verify a machine end to end:

```bash
uv run uiautomation doctor --headless-simulator
uv run pytest --run-integration -m smoke --headless-simulator
```

Create/delete lifecycle journeys use an explicitly isolated simulator; see
[lifecycle testing](lifecycle-testing.md) for their opt-in options and cleanup contract.

### Observed Calendar startup crash

On a freshly erased test simulator, MobileCal produced a FRONTBOARD
`0x8BADF00D` process-launch watchdog report: background launch exceeded the
OS's 30-second allowance while the main thread loaded dependent libraries.
The report preceded WebDriverAgent session readiness and the first test-driven
Calendar activation. Both saved-data lifecycle cases subsequently passed.
This does not establish why library loading was slow, or make that run crash-free.

When a crash dialog appears, preserve its `.ips` report from
`~/Library/Logs/DiagnosticReports/` beside the run's Appium log. Compare the crash
time with session startup and test actions before attributing it to a locator or
data operation. A longer pytest timeout does not change the OS launch watchdog.
