# UIAutomation

Test nine built-in iOS apps with Python and Appium or with native Swift and
XCUITest. Both suites use the same CLI for simulator selection, reports and
email. Python also supports physical devices and device-free unit tests.

[Setup](docs/setup.md) · [Swift](swift/README.md) · [Reports and email](docs/reporting.md) · [CI](docs/ci.md)

## Quick start

Unit tests need Python 3.12+ and [uv](https://docs.astral.sh/uv/). Run these
commands from the repository root. You can skip Xcode and device setup.

```bash
uv sync
uv run uiautomation unit
```

For iOS tests, use a Mac with Xcode 27+ and an English-language iPhone
simulator. Python device tests also need Node.js, Appium and the XCUITest
driver. Follow [setup](docs/setup.md) to install them. The [native Swift
suite](swift/README.md#run) can run directly from Xcode.

```bash
uv run uiautomation devices             # Show the default simulator and why it won
uv run uiautomation doctor              # Check Python device-test prerequisites
uv run uiautomation smoke               # Python, 10 checks
uv run uiautomation swift --plan Smoke  # Swift, 10 checks
```

The CLI picks the newest installed runtime with a standard iPhone, including
betas. It prefers iPhone 18 Pro on that runtime. An available 27.3 simulator
wins over a booted 27.2 simulator. Both regular suites passed on
iPhone 18 Pro with iOS 27.3. App layouts and seed data can vary by runtime.

Python starts or reuses local Appium. The first simulator run can spend up to
10 minutes building WebDriverAgent. Later runs reuse it until the Xcode or
WebDriverAgent version changes.

## Run tests

Run these commands with `uv run uiautomation` from the repository root.

| Command | What runs |
| --- | --- |
| `unit` | Python framework tests, no device |
| `smoke` | App launch, Messages compose/cancel and Maps searches |
| `journey` | Multi-screen flows excluding saved-data tests and Maps guidance |
| `integration` | Regular Python device tests |
| `all` | Python unit and integration tests |
| `swift` | Native XCUITest suite. Choose `--plan Smoke` or `--plan Journey` for a subset |
| `rerun` | Failures from the most recently finished Python run |

### Choose apps and tests

```bash
uv run uiautomation all
uv run uiautomation all maps
uv run uiautomation smoke calendar maps --os 27.3
uv run uiautomation swift calendar maps --os 27.3
uv run uiautomation journey safari
uv run uiautomation integration tests/integration/test_maps.py::test_place_directions_round_trip
uv run uiautomation smoke -m "not maps and not network"  # 8 offline checks
```

Use the app names in [Current coverage](#current-coverage) in lowercase.
Maps searches and the Safari apple.com journey need internet. Only the
Safari journey carries the `network` marker. Local Safari tests use
[fixture pages](tests/integration/fixtures/site/) served on `127.0.0.1`.

For Python, `-k` filters test names and `-m` narrows a preset. An explicit
pytest path or test ID replaces the preset selection and keeps its opt-in
flags. Put runner options before `--`. Arguments after it go directly to
pytest or xcodebuild, so a second `-m` there overrides earlier markers.

```bash
uv run uiautomation integration --device "iPhone 18 Pro" -- --maxfail=1
uv run uiautomation all -h
```

### Choose a target

Use `--device` for an exact simulator name and `--os` for an exact runtime.
**`--udid` selects a physical device in Python and a simulator in Swift.**
See [simulator selection](docs/setup.md#choose-a-simulator) and
[physical device setup](docs/setup.md#physical-devices).

```bash
uv run uiautomation all -n 2
uv run uiautomation smoke --appearance dark
uv run uiautomation smoke --content-size accessibility-extra-extra-extra-large
```

Python [parallel runs](docs/setup.md#run-simulator-tests-in-parallel) create
and reuse a simulator per worker. Display changes are restored after the run.
Physical devices, saved-data tests and Maps guidance run serially.

### Opt-in tests

For saved-data tests and Maps guidance, use a [dedicated disposable simulator](docs/lifecycle-testing.md) without
personal accounts. Replace the names below with existing simulator names.
The Photos lifecycle leaves the deleted image in Recently Deleted.

```bash
uv run uiautomation integration -m lifecycle --lifecycle --device "UIAutomation Lifecycle"
uv run uiautomation integration -m maps_navigation --maps-navigation --device "UIAutomation Maps"
```

Python requires an explicit simulator name for both options. Swift accepts an
explicit name or simulator UDID. See [Swift opt-ins](swift/README.md#opt-in-tests).
For Python options and direct pytest examples, see the
[option reference](docs/setup.md#python-options).

## Reports and email

```bash
uv run uiautomation all --email-preview
uv run uiautomation swift --plan Smoke --email-preview
```

Both commands run tests and save a preview without sending mail. For a
device-free preview, use `uv run uiautomation unit --email-preview`.
After [configuring SMTP and Keychain](docs/reporting.md#sender-setup), use
`uv run uiautomation all --email` to send one summary. Plain pytest never
sends email.

Each CLI run prints its own `artifacts/local-<id>/` folder. Use
`--artifacts-dir PATH` to change the parent directory.

| File in the run folder | When to open it |
| --- | --- |
| `email.html` and `email.txt` | Preview the styled summary and plain-text fallback on email or preview runs |
| `report.html` | Inspect failures first, then results by app and skipped cases. Expand **Unit tests** in Python `all` |
| `pytest.html` | Inspect local tracebacks, captured output and evidence links on Python email or preview runs |
| `<run-id>/run.json` | Check the target, commit, timings and outcomes |

Swift creates `report.html` on every CLI run. Python creates it for email
and preview runs with final results. The attachment can include failure
screenshots. Review them for app data before sharing. Raw Python logs and
tracebacks stay local. See [failure evidence](docs/reporting.md).

### Review and rerun

```bash
uv run uiautomation dashboard                 # Generate reports/dashboard.html
uv run uiautomation history --limit 15
uv run uiautomation history --flaky --runs 20
uv run uiautomation rerun
```

Open the generated dashboard in a browser. It covers both runners.
[`rerun`](docs/reporting.md#rerun-failures) skips Swift runs and reuses
the recorded Python simulator and opt-ins. For a physical device, supply
`--udid` and `--team-id` again.

### After an iOS update

```bash
uv run uiautomation locators
uv run uiautomation accessibility
uv run uiautomation snapshots --os 27.2
uv run uiautomation snapshots --os 27.3
uv run uiautomation compare --from 27.2 --to 27.3
```

These diagnostic presets check key locators, look for unlabeled controls and
record screen structure. Use two installed runtimes for [comparison](docs/reporting.md#compare-ios-runtimes).
If simulators are still starting after an update, see [setup troubleshooting](docs/setup.md#after-a-macos-or-xcode-update).

## Current coverage

| App | Bundle ID | Automated coverage |
| --- | --- | --- |
| Settings | `com.apple.Preferences` | Home readiness, General/About, plus physical-device Wi-Fi, display, search, and radio cases |
| Calendar | `com.apple.mobilecal` | Onboarding, verified date navigation, owned draft cleanup, calendar lists, and opt-in saved-event lifecycle |
| Contacts | `com.apple.MobileAddressBook` | Opt-in create, relaunch, exact-name search, Unicode editing, deletion, and cleanup |
| Messages | `com.apple.MobileSMS` | Home, compose/cancel, recipient text, plain/Unicode/multiline drafts, discard, and seeded-conversation navigation |
| Maps | `com.apple.Maps` | Apple Park simulated location by default, location allow/deny, search editing, driving/walking previews, and opt-in guidance |
| Reminders | `com.apple.reminders` | Lists overview past first-launch screens, default list round trip, discarded draft, and opt-in create/complete/delete lifecycle |
| Safari | `com.apple.mobilesafari` | Local fixture pages (links, Back, form input) and an apple.com menu journey |
| Photos | `com.apple.mobileslideshow` | Library readiness, viewer date check, and opt-in imported-photo Favorite/delete lifecycle |
| Files | `com.apple.DocumentsApp` | On My iPhone and Recently Deleted, and opt-in folder create/rename/delete/purge lifecycle |

Messages tests never send messages. Maps sets the simulator location to
Apple Park. With location access denied, the route tests enter the Palace
of Fine Arts as the origin. The round trip opens **Steps** and **Details**
and checks for driving instructions to Golden Gate Bridge and back.
A separate test switches between driving and walking previews. Only the
opt-in guidance test starts navigation from My Location.

See [Maps](docs/maps-testing.md), [Messages](docs/messages-testing.md),
[Reminders](docs/reminders-testing.md), [Safari](docs/safari-testing.md),
[Photos](docs/photos-testing.md), [Files](docs/files-testing.md) and
[Calendar and Contacts lifecycle tests](docs/lifecycle-testing.md).

## Development

Python [page objects](src/uiautomation/pages/) and [pytest plugins](src/uiautomation/plugins/)
support [unit tests](tests/unit/) and [device tests](tests/integration/).
See [writing Python tests](docs/setup.md#writing-tests) for fixture and page
object examples, and [Swift layout](swift/README.md#layout) for test plans.

```bash
uv run ruff format .
uv run ruff check .
uv run pyright
uv run pytest
uv run python scripts/check_swift_plans.py
uv build
```

On pushes and pull requests, Linux runs Python checks and validates Swift test plans.
Changes to Swift, shared Safari fixtures or the Swift build workflow also
trigger a hosted simulator build on pull requests and pushes to `main`.
Scheduled simulator tests require a dedicated Mac and `ENABLE_SIMULATOR_CI=true`.
See [CI setup](docs/ci.md).

## License

MIT, as declared in [pyproject.toml](pyproject.toml).
