# Run reports and failure evidence

Every executed pytest session writes `artifacts/<run-id>/run.json`, even when
all tests pass. `--artifacts-dir PATH` changes the root; collect-only runs do not
write reports or probe native tools.

The manifest records:

- Repository commit, Python and package versions, and host operating system.
- Working-tree dirty status (`null` when unavailable), including untracked files.
  Filenames and file contents are not recorded.
- Selected repository test names and case count, with parameter values omitted.
  A small allowlist records numeric/boolean execution options; raw command lines,
  marker expressions, server URLs, signing teams, and credentials are excluded.
  Selection therefore aids reproduction but is not an exact replay command.
- Requested and then resolved device name/runtime when a driver config or session
  becomes available. Runs without those fixtures retain the CLI requests, which
  are unset by default; no device is selected just to produce a report.
- Local Xcode, Appium, and XCUITest driver versions for integration runs only.
  Missing tools produce `null`; version probes have bounded timeouts. An external
  Appium server may use different versions, so local versions are labeled as such.
- Negotiated capabilities from a small allowlist: platform, runtime, device name,
  automation engine, app bundle, reset/headless settings, timeout, language/locale.
  UDIDs, signing teams, provider credentials, unknown fields, and URLs are omitted.
- Start/end timestamps, total elapsed seconds, exit status, and each test's
  setup/call/teardown outcome and duration. A teardown failure makes the combined
  test outcome failed even if its assertion phase passed.

For parallel unit tests, the controller manifest (`worker: null`) includes all
worker results. Worker manifests are also retained. Parallel simulator runs work the
same way, with each worker recording its own simulator as its target.
Device runs save each phase immediately. Unit-only runs save every 60 phases,
on any failure and again at session end. A hard stop can lose the last batch.
A filesystem error is logged without changing the test result.

The `operation_seconds` field breaks down work inside a Python phase. Timed
operations include driver startup, termination, launch, readiness checks and
Maps location and permission setup. The first test can include the cost of the
session shared by subsequent tests. Operation times are already included in
the phase duration.

## HTML and JUnit

```bash
uv run pytest tests/unit --html=reports/unit.html --self-contained-html \
  --junitxml=reports/unit.xml

uv run pytest --run-integration -m smoke \
  --html=reports/simulator.html --self-contained-html \
  --junitxml=reports/simulator.xml
```

On failure, each HTML result shows the screenshot inline and links to the available
`screen.png`, `page.xml`, `appium.log`, and `failure.json`. Links are relative to the
report, so the HTML and the artifact tree can move together. `--self-contained-html`
embeds the screenshot itself (simulator screenshots are about 300 KB; ones over 2 MB stay
links so emailed reports fit the 10 MB attachment limit); other evidence remains separate
linked files.

Every run, CLI or direct pytest, ends with a **Failure artifacts** section listing each
failed test's `screen.png`, `page.xml`, and `failure.json` paths. Download/extract the complete CI
bundle and open `reports/unit.html` or `reports/simulator.html` locally.

Failure capture runs independently for screenshots, XML, and logs. Missing
evidence is recorded in `failure.json` instead of masking other captures. Setup
and teardown failures receive evidence too when a driver is available. External
Appium servers must provide their logs separately.

Local simulator failures also collect up to five recent `.ips` crash reports
for the marked app and selected simulator. Host reports must contain matching
simulator identity; reports inside the selected simulator's CrashReporter folder
are already scoped. Collection starts at test setup, excludes old/unrelated
reports and files over 10 MB, and limits scanning to two seconds. Late-arriving
reports may be absent; no crash report does not prove the app did not crash.
Physical-device and legacy `.crash` reports are not collected. Crash reports are
linked alongside screenshots and contain unsanitized diagnostic data too.

## Offline dashboard

Run from the checkout, then open `reports/dashboard.html` in a browser.

```bash
uv run uiautomation dashboard
uv run uiautomation dashboard --runs 50 --output reports/recent.html
uv run uiautomation dashboard --artifacts-dir /path/to/extracted-runs
```

Regenerate after new runs. The report reads finished iOS controller manifests,
deduplicates run IDs and skips worker copies, unit results and malformed records.
Filter by app, runner or iOS version. Switch the chart between pass rate and
median duration. Each point represents a run in chronological order.

- Pass rate divides passes by executed tests. Skips and infrastructure errors
  contribute no passes or failures. The app table groups results by iOS version.
- Duration uses passing tests. Python includes setup, call and teardown.
  Swift uses XCTest durations. Compare similar test selections on the same
  device before drawing conclusions about speed.
- The stability table counts changes between pass and fail for a test on the
  same target, runtime, display settings and runner. A fix can also cause a flip.
- Search failures and expand a row for available evidence. The page contains
  local test IDs, target names and timings. Screenshots, logs and reports stay
  in the artifacts directory. Keep the relative paths intact if moving the page.
  Review both the page and linked files before sharing them.

## Compare runs

```bash
uv run uiautomation history --artifacts-dir artifacts --limit 15
uv run uiautomation history --artifacts-dir artifacts --json
```

The command reads `run.json` files recursively, excludes worker/unfinished/malformed manifests,
deduplicates run IDs, and groups by test, target kind, device name, and runtime.
Setup or teardown failures count as failed tests even when the call passed.
Output ranks recurring failures then median total duration, with setup duration
shown separately. Mixed passing/failing outcomes flag investigation candidates;
they do not prove flakiness because code and environment can differ across runs.
No retries run automatically. Extract multiple CI bundles under one artifact root
to compare their manifests; keep each run's unique directory name.

## Compare iOS runtimes

When a new iOS version arrives, run the same suites on a simulator for each runtime,
then compare them:

```bash
uv run uiautomation locators  --device "iPhone 18 Pro" --os 27.3
uv run uiautomation smoke     --device "iPhone 18 Pro" --os 27.3
uv run uiautomation snapshots --device "iPhone 18 Pro" --os 27.3
# ...and the same on 27.2 if it has no recent runs, then:
uv run uiautomation compare --from 27.2 --to 27.3 --device "iPhone 18 Pro"
uv run uiautomation compare --from 27.2 --to 27.3 --json
```

Run `locators` first: after an update most failures are renamed controls, not
behavior changes. A test that fails while its screen's locators still match is
worth investigating.

`compare` reads every `run.json` under `--artifacts-dir` and uses, for each runtime,
the newest result of each test and the newest snapshot of each screen, so partial
runs combine. It reports:

| Section | Meaning |
| --- | --- |
| Regressed | Passed on `--from`, fails on `--to` |
| Fixed | Failed on `--from`, passes on `--to` |
| Still failing | Fails on both |
| Newly skipped | Ran on `--from`, skipped on `--to` |
| Failed after being skipped | Skipped on `--from`, failed on `--to` |
| Passed after being skipped | Skipped on `--from`, passed on `--to` |
| Only run on … | Tests with results on one runtime only, such as new tests |
| Screens with UI changes | Elements newly visible (`+`) and no longer visible (`-`) per screen |

Only a pass changing to a failure triggers regression exit code 1. `--device` limits
both sides to one simulator name; without it, runs on every device count.

### UI snapshots

`uiautomation snapshots` opens each app's main screens (the same ones `locators`
checks) and saves `snapshots/<screen>.json` beside the run's `run.json`. A snapshot
lists the visible elements as `Type: identifier | label`, with a count for repeats.
To keep two runtimes' snapshots comparable, it leaves out positions, values and the
keyboard, replaces UUIDs with `<id>`, memory addresses with `<address>`, clock times
with `<time>`, other digits with `#`, and month, weekday and relative-day names with
`<date>`, and cuts text after 80 characters. The raw page source is saved beside each
snapshot as `<screen>.xml` and re-read with the current rules, so improved rules also
apply to runtimes you can no longer run. Elements with neither an identifier
nor a label are structure and are left out.

Snapshots hold visible elements only, so `-` means gone, hidden or renamed: an element
that still exists but stopped reporting itself visible shows as `-`. A changed label
shows as one element on each side. New buttons, rows and sheets on the `+` side are
where new features appeared and may need tests. Screens
show what was visible when captured, so a sheet or prompt open at that moment
appears too.

## Rerun failures

```bash
uv run uiautomation rerun
uv run uiautomation rerun --timeout 600     # Options given now replace recorded ones
```

Finds the most recently finished run under `--artifacts-dir` and runs only the tests that
failed in any phase (setup, call, or teardown), by exact test ID. The recorded simulator,
iOS version, timeout, and opt-in flags (`--run-lifecycle`, `--run-diagnostics`, ...) are
reapplied, so a lifecycle failure reruns as a lifecycle test. Reruns are serial. Each rerun
writes its own manifest, so repeating `rerun` narrows to what still fails. Manifests do not
store device UDIDs: after a physical-device run, pass `--udid` and `--team-id` again.

### Flaky tests

```bash
uv run uiautomation history --flaky --runs 20
```

`--flaky` keeps only tests that both passed and failed on the same target. Each row shows
its fail rate (skips excluded), its outcomes oldest first (`FFPFPP`), and its flips: how often
the result changed between pass and fail. Rows rank by flips, so a test that keeps
alternating appears above a regression that was fixed and stayed fixed (`FFFFPPPP`, one
flip). `--runs N` keeps only the most recently finished runs.

## Locator health

```bash
uv run uiautomation locators
```

Opens Settings, Calendar (home and editor), Messages (home and compose), Contacts, and Maps,
then reports every locator listed in each page's `HEALTH_LOCATORS` that matches nothing.
Run it after installing a new iOS runtime: one report names all renamed controls, instead of
tests failing one at a time. The checks carry the `diagnostic` and `locators` markers, so
regular suites skip them. List only controls that are always present once the page is
ready; rows below the fold and state-dependent controls belong in normal tests.


## Accessibility labels

```bash
uv run uiautomation accessibility
```

Opens the same screens as the locator health check and reports every visible control that
VoiceOver can focus but cannot name: Buttons, Switches, text and search fields, Sliders,
and Links that are `accessible` with an empty label. One device-side predicate query does
this per screen (a full `page_source` snapshot is avoided on iOS 27). Controls nested in a
labelled, focusable row, such as Calendar's inner all-day toggle, are not accessible
themselves and are not reported. `test_detector_reports_an_unlabeled_web_button` loads a
fixture page with an icon-only button to prove the check reports it. The checks carry the
`diagnostic` and `accessibility` markers, so regular suites skip them.

## Opt-in local email

Run these commands from the repository root:

```bash
# Normal run: no email configuration, credentials, or network access for reporting
uv run uiautomation unit

# Preview: generates report.html and email.txt without contacting an email service
uv run uiautomation unit --email-preview

# After configuring a sender: one summary per explicitly requested run
uv run uiautomation smoke --email
```

Suites are `unit`, `integration`, `all`, `smoke`, and `journey`. `integration`
runs the full regular device selection, and `all` includes unit tests as well.
Both enable integration execution without a marker filter. Diagnostics, saved-data
lifecycle, and Maps guidance still need explicit opt-in flags; lifecycle and guidance
also require an explicitly named simulator. The journey preset excludes saved-data
and Maps navigation cases. For example:

```bash
uv run uiautomation integration --email
uv run uiautomation all --email
```

Common device, timeout, marker/name selection, reset, and opt-in options work
directly after the suite command. Put other pytest arguments after `--`; they
can override pytest selection. Put runner settings before `--`. Existing
`uiautomation run --suite NAME` commands remain supported. Plain
`uv run pytest` never sends these emails.

Each invocation owns `artifacts/local-<id>/`, so email cannot pick up an older
run's report. Messages include counts, failing test names and phases, elapsed
time, target, and commit. Parameter values and tracebacks are omitted from the
summary text. Each email or preview run also generates a self-contained pytest-html
report at `artifacts/local-<id>/report.html`. Live delivery attaches it as
`report.html`; no extra pytest flags are needed. An explicit `--html` path after
`--` is honored, with self-contained assets enabled automatically. Only a report
created or updated during this invocation can be attached.

The attached report contains pytest details, including captured output and failure
tracebacks. Screenshot, XML, crash, and Appium log files remain local; HTML evidence
links work when the report is opened beside the corresponding artifact tree.
Downloading the attachment alone does not include those files. The summary gives
the local artifact path. Missing/unreadable reports or reports larger than 10 MB
are explained in the summary and omitted, so reporting failures can still be emailed.
If pytest fails before producing a manifest, the email reports its exit status
without inventing test counts. Collection errors and interrupted runs may have
incomplete summaries.

### Swift (XCUITest) runs

The Swift suite in `swift/` reports through the same code and the same sender setup:

```bash
uv run uiautomation swift --plan Smoke                  # record run.json and report.html
uv run uiautomation swift --plan Smoke --email-preview  # also write email.txt and email.html
uv run uiautomation swift RemindersTests --email        # send
```

`swift/run-tests.sh --email` and `--email-preview` do the same thing; without either
flag the script is a plain `xcodebuild` run and records nothing.

Every `uiautomation swift` run saves, under `artifacts/local-<id>/`:

| File | Contents |
| --- | --- |
| `<run-id>/results.xcresult` | Xcode's result bundle: step logs, screen recordings, hierarchies |
| `<run-id>/xcodebuild.log` | xcodebuild's full output |
| `<run-id>/run.json` | The run in the pytest manifest shape, marked `"runner": "xcuitest"` |
| `report.html` | One self-contained page: verdict, failures with message and screenshot, results by app, skipped tests with reasons |
| `email.txt`, `email.html` | The summary's text and HTML bodies (email and preview runs) |

If startup fails or XCTest produces no readable results, the manifest records
`infrastructure_error` with empty results. The dashboard shows these runs
separately. Runtime comparison ignores unfinished runs and infrastructure errors.
The Swift command preserves the original process status even if reporting fails.

Because the manifest has the pytest shape, `uiautomation history` lists Swift tests
(as `swift::<Class>/<test>`) beside the Python ones. `uiautomation rerun` drives pytest
and ignores Swift runs. The email carries an HTML summary with a plain-text fallback
and attaches `report.html`. Screenshots over 2 MB are left out of the report, and a
report over 10 MB is rebuilt without screenshots. The command exits with
`xcodebuild`'s status whatever happens to reporting.

While it runs, the terminal shows one line per test, grouped by app, with skip reasons
and failure messages under their tests. If the build fails before any test runs, the
compiler errors are printed instead. `--verbose` prints xcodebuild's own output.

### Sender setup

Copy `email.example.json` to `email.local` and fill in your provider's SMTP
host, port, security mode, username, authorized sender, and recipient.
`email.local` is ignored by Git. `--email-config PATH` can select another file.
Use `starttls` for STARTTLS or `ssl` for implicit TLS; unencrypted SMTP is not
supported. Recipient and sender are single plain addresses.

Store the SMTP password/app password in macOS Keychain as a generic password:
service/name `uiautomation.smtp`, account matching `username` exactly. Create
the entry in Keychain Access; do not put the password in the JSON file, shell
history, or repository. The runner retrieves that entry only after an explicit
`--email` run. A Keychain access prompt may require approval on first use.

Pytest does not supply an email account. Use an SMTP service that supports
username/password authentication over TLS. Providers requiring OAuth-only SMTP
need a separate OAuth integration; this sender does not implement OAuth.
Any supported sender can deliver to a Hotmail recipient.

Email failures print a warning and save `email-status.json`, but retain pytest's
exit status. The preview/summary is saved as `email.txt`. SMTP operations have
timeouts, and delivery is not retried automatically because an ambiguous response
could otherwise cause duplicate messages. No scheduler or email subscriptions
are installed.

The capability allowlist applies only to the manifest. Screenshots, page XML,
tracebacks, and Appium logs are diagnostic content and are not scrubbed; use
test-owned data on the dedicated CI simulator and review bundles before sharing.
