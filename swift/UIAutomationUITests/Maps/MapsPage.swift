import CoreLocation
import XCTest

/// Maps search, route previews, and simulated navigation, observed on the English
/// iOS 27 simulator.
/// Port of src/uiautomation/pages/maps/maps_page.py.
@MainActor
struct MapsPage {
    nonisolated static let bundleID = "com.apple.Maps"
    /// Every Maps test runs with the simulator located at Apple Park, Cupertino.
    nonisolated static let applePark = CLLocation(latitude: 37.3349, longitude: -122.00902)
    nonisolated static let networkTimeout: TimeInterval = 45

    enum Mode: String {
        case drive = "DriveButton"
        case walk = "WalkButton"
    }

    let app: XCUIApplication

    static let search = "MapsSearchTextField"
    static let home = "HomeView"
    static let place = "PlaceHeaderView"
    static let directions = "ActionRowItemTypeDirections"
    static let route = "IOSRoutePlanningOverview"
    // iOS 27.2 replaced CardButtonTypeClose with "close" (place) and "CloseButton" (directions).
    static let cardCloseNames = ["CardButtonTypeClose", "close", "CloseButton"]
    static let recenter = "UserLocationButton"
    static let navTray = "NavTray"

    private var cardClose: XCUIElement? {
        app.buttons.matching(
            NSPredicate(
                format: "identifier IN %@ OR label IN %@", Self.cardCloseNames, Self.cardCloseNames)
        ).allElementsBoundByIndex.first(where: \.isVisible)
    }

    private var applePark: XCUIElement? {
        app.otherElements.matching(
            NSPredicate(format: "label BEGINSWITH %@", "Apple Park Visitor Center")
        ).allElementsBoundByIndex.first(where: \.isVisible)
    }

    nonisolated static let etaSheet = "Get Notified When Friends Share Their ETAs"

    /// What `dismissKnownOnboarding` does on each successive call while one sheet stays open.
    /// A sheet's own buttons come first. Maps has been seen ignoring "Not Now" on the ETA
    /// sheet for 45 s, so other ways out follow, each given a second call to take effect.
    /// Matches STUCK_SHEET_STEPS in src/uiautomation/pages/maps/maps_page.py.
    nonisolated static let stuckSheetSteps = [
        "tap its button", "tap its button",
        "swipe down", "wait",
        "tap its button by position", "wait",
        "Enable Notifications, then decline", "wait", "wait",
    ]

    /// Calls so far on each sheet that is still open, and the last step taken on it.
    final class SheetAttempts {
        var counts: [String: Int] = [:]
        var lastStep: [String: String] = [:]
    }

    private let attempts = SheetAttempts()

    /// Dismiss only recognized Maps prompts; leave unexpected alerts to fail.
    ///
    /// A known sheet that stays open after its own button is tapped twice is closed
    /// another way (see `stuckSheetSteps`), and the step that worked is logged.
    func dismissKnownOnboarding(_ permission: Permission = .deny) throws -> Bool {
        if try SystemPrompts.answer(in: app, context: "Maps", permission: permission) {
            return true
        }
        let sheets: [(heading: String, buttons: [String])] = [
            (Self.etaSheet, ["Dismiss", "Not Now"]),
            ("EnrichmentWarmingSheetGraphic_Light", ["Continue"]),
            ("Choose Your Route Options", ["xmark.circle.fill"]),
        ]
        for sheet in sheets {
            guard app.visible(sheet.heading) != nil else {
                let count = attempts.counts.removeValue(forKey: sheet.heading) ?? 0
                if let step = attempts.lastStep.removeValue(forKey: sheet.heading), count > 2 {
                    print("MapsPage: sheet '\(sheet.heading)' closed after: \(step)")
                }
                continue
            }
            let attempt = attempts.counts[sheet.heading, default: 0]
            attempts.counts[sheet.heading] = attempt + 1
            guard attempt < Self.stuckSheetSteps.count else {
                var tried: [String] = []
                for step in Self.stuckSheetSteps where !tried.contains(step) { tried.append(step) }
                throw PageError(
                    "Maps sheet '\(sheet.heading)' stayed open after \(attempt) attempts: "
                        + tried.joined(separator: ", "))
            }
            let step = Self.stuckSheetSteps[attempt]
            if attempt >= 2, step != "wait" {
                print(
                    "MapsPage: sheet '\(sheet.heading)' is still open after \(attempt) attempts; "
                        + "trying: \(step)")
            }
            try takeSheetStep(step, heading: sheet.heading, buttons: sheet.buttons)
            return true
        }
        return false
    }

    /// Carry out one step of `stuckSheetSteps` on an open sheet.
    private func takeSheetStep(_ step: String, heading: String, buttons: [String]) throws {
        if step == "wait" { return }
        attempts.lastStep[heading] = step
        switch step {
        case "swipe down":
            app.swipeDown()
            return
        case "Enable Notifications, then decline":
            // The notification prompt that follows is declined by SystemPrompts.answer on
            // the next call. Other sheets have no such button, so they just wait.
            if heading == Self.etaSheet, let control = app.visible("Enable Notifications") {
                control.tap()
            }
            return
        default:
            break
        }
        for button in buttons {
            guard let control = app.visible(button) else { continue }
            if step == "tap its button by position" {
                control.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
            } else {
                control.tap()
            }
            return
        }
        throw PageError("Known Maps sheet has no dismiss control: \(heading)")
    }

    /// Wait through known onboarding and asynchronous service responses for a control.
    @discardableResult
    func readyControl(
        _ what: String, permission: Permission = .deny, _ find: () -> XCUIElement?
    ) throws -> XCUIElement {
        var found: XCUIElement?
        try waitUntil(timeout: Self.networkTimeout, "Maps never showed \(what)") {
            if try dismissKnownOnboarding(permission) { return false }
            found = find()
            return found != nil
        }
        return found!
    }

    @discardableResult
    func readyControl(_ identifier: String, permission: Permission = .deny) throws -> XCUIElement {
        try readyControl(identifier, permission: permission) { app.visible(identifier) }
    }

    /// Require a home card and usable search field.
    func waitUntilReady(_ permission: Permission = .deny) throws {
        try readyControl(Self.home, permission: permission)
        try readyControl(Self.search, permission: permission)
    }

    /// Center the map on the simulated location and require nearby Apple Park.
    func recenterAtApplePark() throws {
        try readyControl(Self.recenter, permission: .allow).tap()
        try readyControl("My Location", permission: .allow)
        try readyControl("Apple Park Visitor Center", permission: .allow) { applePark }
    }

    /// The search query, treating the placeholder as empty.
    var query: String { app.element(Self.search).textValue }

    /// Replace the query without selecting a suggestion or submitting it.
    func editSearch(_ query: String) throws {
        let field = try readyControl(Self.search)
        field.replaceText(with: query)
        try waitUntil("Maps search shows '\(self.query)', not '\(query)'") { self.query == query }
    }

    /// Submit a specific query and require its expected place card.
    func searchPlace(_ query: String, expectedName: String) throws {
        try editSearch(query)
        // Return submits the search, with or without the software keyboard on screen.
        app.element(Self.search).typeText("\n")
        var openedSuggestion = false
        try readyControl("the \(expectedName) place card") {
            if let place = app.visible(Self.place) { return place }
            // A list of matches instead of a card: open the row for this place, once.
            if !openedSuggestion,
               let row = app.buttons.matching(identifier: "MultiTextView").allElementsBoundByIndex
                .first(where: { suggestion in
                    suggestion.isVisible && suggestion.label.hasPrefix("\(expectedName),")
                        && !suggestion.label.contains("Search Nearby")
                })
            {
                row.tap()
                openedSuggestion = true
            }
            return nil
        }
        try assertPlace(expectedName)
    }

    /// Verify place identity and an available Directions action.
    func assertPlace(_ expectedName: String) throws {
        let label = try readyControl(Self.place).label
        let name = label.components(separatedBy: ",").first ?? ""
        guard name == expectedName else { throw PageError("Maps opened the wrong place: \(label)") }
        try readyControl(Self.directions)
    }

    /// Open route planning from the current place card.
    func openDirections() throws {
        try readyControl(Self.directions).tap()
        try readyControl(Self.route)
    }

    enum WaypointRow: String {
        case origin = "Choose an origin"
        case addStop = "Add Stop"
    }

    /// Open only the requested planner row. The first visible button can be the destination.
    func chooseWaypoint(_ row: WaypointRow, place: String, city: String) throws {
        let target = app.staticTexts.matching(
            NSPredicate(format: "identifier == %@ AND label == %@", "WaypointNameText", row.rawValue)
        )
        try readyControl(row.rawValue) {
            target.allElementsBoundByIndex.first(where: \.isVisible)
        }.tap()
        try readyControl("WaypointSearchField").replaceText(with: "\(place) \(city)")
        let results = app.tables["RouteSearchResultsTableView"].buttons.matching(
            identifier: "MultiTextView")
        try readyControl("\(place) in \(city) for \(row.rawValue)") {
            results.allElementsBoundByIndex.first { result in
                guard result.isVisible else { return false }
                let parts = result.label.components(separatedBy: ", ")
                return parts.first == place && parts.dropFirst().contains(city)
                    && !parts.contains("Search Nearby")
            }
        }.tap()
        try readyControl(Self.route)
    }

    /// Ordered endpoint labels, excluding the Add Stop affordance.
    func waypoints() -> [String] {
        app.descendants(matching: .any).matching(identifier: "WaypointNameText")
            .allElementsBoundByIndex
            .filter(\.isVisible).map(\.label).filter { $0 != "Add Stop" }
    }

    func requireWaypoints(_ expected: [String]) throws {
        try waitUntil("Expected Maps stops \(expected), found \(waypoints())") {
            waypoints() == expected
        }
    }

    /// Ignore the arrival clock and badges when comparing two route previews.
    private static func metrics(_ label: String) -> [String]? {
        func positiveMetric(_ pattern: String) -> String? {
            guard let regex = try? NSRegularExpression(pattern: pattern),
                  let match = regex.firstMatch(
                    in: label, range: NSRange(label.startIndex..., in: label)),
                  let range = Range(match.range(at: 1), in: label),
                  let full = Range(match.range, in: label),
                  let value = Double(label[range].replacingOccurrences(of: ",", with: "")),
                  value > 0
            else { return nil }
            return String(label[full])
        }
        guard let duration = positiveMetric(#"(\d+(?:\.\d+)?)\s*(?:min|hr|hour|day)\b"#),
              let distance = positiveMetric(#"(\d+(?:[.,]\d+)?)\s*(?:mi|km|ft|m)\b"#)
        else { return nil }
        return [duration, distance]
    }

    static func validSummary(_ label: String) -> Bool {
        metrics(label) != nil
    }

    /// Require positive duration and distance, ignoring a previous mode's stale preview.
    func routeSummary(previous: String? = nil) throws -> String {
        let oldMetrics = previous.flatMap(Self.metrics)
        let cells = app.otherElements.matching(identifier: "RoutePlanningCell")
        let named = NSPredicate(format: "identifier BEGINSWITH %@", "TitleLabel-SubtitleLabel")
        var summary = ""
        try waitUntil(timeout: Self.networkTimeout, "Maps never showed a valid route summary") {
            if try dismissKnownOnboarding() { return false }
            // Current iOS exposes the summary as text; older releases as a container.
            let candidates =
                cells.children(matching: .staticText).matching(named).allElementsBoundByIndex
                + cells.children(matching: .other).matching(named).allElementsBoundByIndex
            for candidate in candidates where candidate.isVisible {
                let label = candidate.label
                if let metrics = Self.metrics(label), metrics != oldMetrics {
                    summary = label
                    return true
                }
            }
            return false
        }
        return summary
    }

    /// A manual origin previews the steps. Only My Location starts live guidance.
    func openSteps(to destination: String) throws {
        try readyControl("StepsLabel-StepsLabel").tap()
        try readyControl(Self.navTray)
        let tray = try readyControl("DefaultLabel").label
        guard tray.hasPrefix("To \(destination),") else {
            throw PageError("Maps steps have the wrong destination: \(tray)")
        }
        let maneuver = try readyControl("NavManeuverSignView").label
        guard !maneuver.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw PageError("Maps shows no maneuver")
        }
    }

    private var stepList: XCUIElement {
        app.collectionViews.matching(identifier: "RouteStepListCollectionView").firstMatch
    }

    private var endRouteButton: XCUIElement {
        app.buttons.matching(NSPredicate(format: "label == %@", "End Route")).firstMatch
    }

    private func expandTray() throws {
        if !endRouteButton.isVisible { try readyControl("Card grabber").tap() }
    }

    /// Check the stops and instructions in one snapshot, without pinning street names or ETAs.
    func requireStepDetails(_ expected: [String]) throws {
        try expandTray()
        try readyControl("route details") {
            let details = app.buttons.matching(
                NSPredicate(format: "identifier == %@ AND label == %@", "NavigationCell", "Details")
            ).firstMatch
            return details.isVisible ? details : nil
        }.tap()
        var stops: [String] = []
        var counts: [Int] = []
        try waitUntil(
            timeout: Self.networkTimeout,
            "Expected steps between \(expected), found \(stops) with maneuvers per leg \(counts)"
        ) {
            if try dismissKnownOnboarding() { return false }
            guard stepList.isOnScreen, let list = try? stepList.snapshot() else { return false }
            stops = []
            counts = []
            var maneuvers = 0
            for cell in list.children where cell.elementType == .cell {
                switch cell.identifier {
                case "RouteStepWaypointCollectionCell":
                    if !stops.isEmpty { counts.append(maneuvers) }
                    stops.append(Self.text("PrimaryTextLabel", in: cell) ?? "")
                    maneuvers = 0
                case "RouteStepManeuverCollectionCell":
                    if let instruction = Self.text("SecondaryTextLabel", in: cell),
                       !instruction.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                    {
                        maneuvers += 1
                    }
                default: break
                }
            }
            return stops == expected && counts.allSatisfy { $0 > 0 }
        }
    }

    private static func text(_ identifier: String, in node: XCUIElementSnapshot) -> String? {
        if node.elementType == .staticText && node.identifier == identifier { return node.label }
        for child in node.children {
            if let label = text(identifier, in: child) { return label }
        }
        return nil
    }

    /// Close Details, then end the preview or live route, even after a failed assertion.
    func endNavigation() throws {
        if stepList.isOnScreen {
            try readyControl("close").tap()
            try readyControl(Self.navTray)
        }
        guard app.visible(Self.navTray) != nil else { return }
        try expandTray()
        try readyControl("End Route") {
            endRouteButton.isVisible ? endRouteButton : nil
        }.tap()
        try readyControl(Self.place)
    }

    /// Switch route mode and require its selected state and valid route data.
    @discardableResult
    func selectMode(_ mode: Mode, previous: String? = nil) throws -> String {
        let button = try readyControl(mode.rawValue)
        if !button.isOn { button.tap() }
        try waitUntil("Maps never selected \(mode)") { button.isOn }
        return try routeSummary(previous: previous)
    }

    /// Dismiss owned route/place/search sheets with a bounded cleanup loop.
    func closeToHome() throws {
        var closed = 0
        try waitUntil(timeout: Self.networkTimeout, "Maps cleanup did not reach home") {
            // Late onboarding sheets have their own bounded recovery sequence.
            if try dismissKnownOnboarding() { return false }
            if let close = cardClose ?? app.visible("Close") {
                guard closed < 6 else {
                    throw PageError("Maps cleanup exceeded six sheet dismissals")
                }
                closed += 1
                close.tap()
                return false
            }
            return app.visible(Self.home) != nil && app.visible(Self.search) != nil
        }
    }
}
