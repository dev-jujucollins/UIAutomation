# Maps testing

## Target and scope

Use an iPhone simulator with iOS 27, English UI, and internet access. Any
simulator name works, including automatic target selection. The fixture skips
physical devices before creating a driver session. Existing Appium setup opens
Device Hub for visible runs. An isolated simulator is optional.

```bash
# Optional: create an isolated simulator once
xcrun simctl create "UIAutomation Maps" \
  com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro \
  com.apple.CoreSimulator.SimRuntime.iOS-27-2

uv run pytest --run-integration -m maps
```

The run command uses the default simulator (see `uiautomation devices`). Add
`--device-name` with any existing simulator name to choose one explicitly. The
cases, including the guidance case below, passed on iOS 27.2 in November 2026.

## P0 acceptance cases

| Case | Assertion |
| --- | --- |
| Location denied / allowed | Location prompts are handled with each choice when shown; manual landmark search still works |
| Search editing | Replace and clear landmark/address text; cancel returns home |
| Place details | Search resolves Golden Gate Bridge; place header identity matches and Directions is usable |
| Directions entry | Deny location access, open Directions from the bridge card, enter the Palace of Fine Arts as the origin and confirm both waypoints |
| Round trip | Add the Palace as the return stop, confirm Palace, bridge, Palace in that order, and require updated metrics and a one-stop summary. Open Steps and Details and require instructions for both legs |
| Travel modes | Drive, walk, then drive again. Verify the selected mode, both waypoints and updated duration or distance after each switch |
| Repeatability | Two search/dismiss cycles return to usable home controls |
| Apple Park guidance (opt-in) | Recenter on simulated Apple Park, route from My Location to Golden Gate Bridge, start guidance, and end the route |

Both journeys use the visible Maps planner. On iOS 27.3 the old coordinates
link could report success while Maps stayed on the home screen. Search now
opens the Golden Gate Bridge place card. With location denied, `Choose an origin`
is the starting state. The test opens that row, types `Palace of Fine Arts San
Francisco` and selects the exact landmark and city in the waypoint results.
The round trip uses **Add Stop** to return to the Palace. Both runners
tap **Steps**, check the first maneuver and the final destination, then
open **Details** from the route tray. In that list, the test requires the
Palace, bridge and Palace in order with at least one nonblank instruction
between each pair. A waypoint address or a distance alone cannot pass.
Cleanup closes Details, taps **End Route** and returns to Maps home, even
if the instruction check fails.

With a manual origin, Steps previews the route without using the simulator’s
current location. The travel-mode test stays in the planner. To run both in
their normal suite order, use `uv run uiautomation all maps`.

Network responses receive bounded waits. Assertions do not pin exact ETAs,
route distance, rankings, ratings, business hours, or route geometry.
Missing route metrics fail; a loading/error screen cannot count as a route.
Known fixture destinations are expected to have both driving and walking routes.

## Apple Park default and navigation

Every Maps test sets its selected simulator to
[Apple Park](https://maps.apple.com/place?_provider=9902&address=Apple+Inc.%2C+One+Apple+Park+Way%2C+Cupertino%2C+CA+95014%2C+Estados+Unidos&coordinate=37.3349%2C-122.00902&name=Apple+Park&place-id=I7C250D2CDCB364A)
at `(37.3349, -122.00902)` before launching Maps. The override is cleared
after each test, including a setup or assertion failure. The guidance case is
still opt-in because it starts a route; use a dedicated, explicitly named
simulator. It grants Maps location access, recenters, and checks that Directions
uses **My Location** as the origin for Golden Gate Bridge, that a positive driving
route is available, and that Maps starts guidance with
a maneuver and the expected destination in its navigation tray.

```bash
uv run pytest --run-integration --run-maps-navigation -m maps_navigation \
  --device-name "UIAutomation Maps" --timeout=600
```

Use any existing simulator name in place of `UIAutomation Maps`. The navigation
case skips without `--run-maps-navigation` and requires `--device-name`. No Maps
test changes a physical device's location. With **My Location** as the origin,
**Steps** starts turn-by-turn guidance. Teardown taps **End Route** and dismisses
the place card. The simulator proves guidance starts; real movement, rerouting,
and navigation audio still
require a physical-device test.

## State and cleanup

Both runners allow up to six card-close taps. A late notification sheet follows
its own recovery sequence. Cleanup waits through transitions for both the home
card and search field, with a 45-second total timeout. If the ETA sheet stays
open after all known actions during setup, search or cleanup, Appium backgrounds
Maps once per test to expose any pending widget prompt. It resumes Maps and
rechecks the requested control. An unknown alert or a persistent sheet fails
the test. After termination, the fixture checks only for delayed system alerts
so a late prompt cannot bring Maps back to the foreground.

Before each test, terminate Maps, reset its location authorization, and set its
simulated location to Apple Park. Answer the location prompt when shown. On teardown,
dismiss owned cards,
terminate Maps, and reset location authorization to its unprompted state, even
when setup or assertions fail. The simulated location override is also cleared
after every Maps test. This establishes an unprompted baseline on the selected
simulator; it does not restore the simulator's previous location authorization
or location override. Use an isolated simulator if those states must be preserved.

Known first-run notification, widget-location, advertising information, and route
safety sheets are handled explicitly. Unknown alerts fail instead of being silently accepted.
Notification permission is denied when prompted. Searches may remain in Recents;
tests do not rely on Recents or clear unrelated history. No saved places, calls,
or messages are created. The round trip ends its preview. The Apple Park case ends guidance.

Existing framework hooks capture screenshots, UI hierarchy, and available logs
on failure. Discovery captures are local ignored files under
`artifacts/maps-discovery/`.

## Idle waits

Before each action, WebDriverAgent waits for the app to go idle, by default up to
10 seconds (Appium's `waitForIdleTimeout`). Maps can keep animating, so on some runs
every tap paid the full 10 seconds and `test_search_repeatability`, which does two full
search cycles, passed the 120-second test timeout. The Appium log shows this as
`App animations complete notification not received, will attempt to continue`.
`maps_home` sets `waitForIdleTimeout` to zero for the test and restores the
previous value on teardown. Maps page objects wait for visible state such as
the place card, home card or search field. The readiness check handles permission
prompts once and records the time spent waiting in `run.json`.

## Later coverage

P1: address result identity, unavailable routes,
pan/zoom, search edge cases, network
loss/recovery, app lifecycle, and accessibility.

P2: test-owned saved places and additional travel modes where supported.
Physical devices: GPS accuracy, real movement/rerouting, compass, navigation
audio, and background navigation. Simulator guidance cannot establish these.
