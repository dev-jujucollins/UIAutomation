import CoreLocation
import XCTest

/// Maps journeys on the simulator, including Apple Park guidance.
/// Port of tests/integration/test_maps.py.
///
/// Every test sets the simulator's location to Apple Park and forgets Maps' location
/// permission, so the prompt appears and each test answers it; both are restored afterwards.
final class MapsTests: SystemAppTestCase {
    override class var bundleID: String { MapsPage.bundleID }

    private static let palace = "Palace of Fine Arts"
    private static let city = "San Francisco"
    private static let bridgeQuery = "Golden Gate Bridge San Francisco"
    private static let bridge = "Golden Gate Bridge"

    override func prepareForLaunch() throws {
        try RunOptions.requireSimulator("Maps coverage requires a simulator")
        app.terminate()
        app.resetAuthorizationStatus(for: .location)
        XCUIDevice.shared.location = XCUILocation(location: MapsPage.applePark)
        // Registered first, so they run last: after the cleanup taps and the terminate.
        addCleanup { XCUIDevice.shared.location = nil }
        addCleanup { [app] in app?.resetAuthorizationStatus(for: .location) }
    }

    /// Answer the location prompt as asked and reach Maps home.
    private func maps(_ permission: Permission = .deny) throws -> MapsPage {
        let maps = MapsPage(app: app)
        // Maps can keep animating, and XCUITest then waits a full minute for it to go idle
        // at every tap and keystroke. Maps page objects wait for explicit state instead.
        app.setIdleWaits(enabled: false)
        try maps.waitUntilReady(permission)
        addCleanup { try maps.closeToHome() }
        return maps
    }

    // pytest parametrizes these over values; XCTest gets one method per case.

    /// Both location decisions permit manual place search and dismissal. (smoke)
    func testLaunchAndSearchWithLocationDenied() throws {
        try launchApp()
        try launchAndSearch(.deny)
    }
    func testLaunchAndSearchWithLocationAllowed() throws {
        try launchApp()
        try launchAndSearch(.allow)
    }

    private func launchAndSearch(_ permission: Permission) throws {
        let maps = try maps(permission)
        try maps.searchPlace(Self.bridgeQuery, expectedName: Self.bridge)
        try maps.closeToHome()
    }

    /// Search input can be replaced, cleared, and canceled without selecting a result.
    func testEditClearAndCancelSearchPlace() throws {
        try launchApp()
        try editClearAndCancelSearch("Golden Gate Bridge")
    }
    func testEditClearAndCancelSearchAddress() throws {
        try launchApp()
        try editClearAndCancelSearch("1 Ferry Building San Francisco")
    }

    private func editClearAndCancelSearch(_ query: String) throws {
        let maps = try maps()
        try maps.editSearch(query)
        XCTAssertEqual(maps.query, query)
        try maps.editSearch("Palace of Fine Arts")
        XCTAssertEqual(maps.query, "Palace of Fine Arts")
        try maps.editSearch("")
        XCTAssertEqual(maps.query, "")
        try maps.closeToHome()
    }

    /// Plan a real route through the place card with location access denied.
    private func planDrive(_ maps: MapsPage) throws -> String {
        try maps.searchPlace(Self.bridgeQuery, expectedName: Self.bridge)
        try maps.openDirections()
        try maps.chooseWaypoint(.origin, place: Self.palace, city: Self.city)
        let driving = try maps.selectMode(.drive)
        try maps.requireWaypoints([Self.palace, Self.bridge])
        return driving
    }

    /// Verify driving instructions to the bridge and back to the Palace. (journey)
    func testPlaceDirectionsRoundTrip() throws {
        try launchApp()
        let maps = try maps()
        let outbound = try planDrive(maps)
        try maps.chooseWaypoint(.addStop, place: Self.palace, city: Self.city)
        let roundTrip = try maps.selectMode(.drive, previous: outbound)
        let stops = [Self.palace, Self.bridge, Self.palace]
        try maps.requireWaypoints(stops)
        XCTAssertTrue(roundTrip.components(separatedBy: ", ").contains("1 stop"), roundTrip)
        addCleanup { try maps.endNavigation() }
        try maps.openSteps(to: Self.palace)
        try maps.requireStepDetails(stops)
    }

    /// Drive, walk, and drive again with fresh metrics for the same two places. (journey)
    func testRoutePreviewAndTravelModes() throws {
        try launchApp()
        let maps = try maps()
        let driving = try planDrive(maps)
        let walking = try maps.selectMode(.walk, previous: driving)
        try maps.requireWaypoints([Self.palace, Self.bridge])
        try maps.selectMode(.drive, previous: walking)
        try maps.requireWaypoints([Self.palace, Self.bridge])
        try maps.closeToHome()
    }

    /// Two complete search/dismiss cycles leave no blocking route or place card. (journey)
    func testSearchRepeatability() throws {
        try launchApp()
        let maps = try maps()
        for _ in 0..<2 {
            try maps.searchPlace(Self.bridgeQuery, expectedName: Self.bridge)
            try maps.closeToHome()
        }
    }

    /// Start driving guidance from simulated Apple Park to Golden Gate Bridge.
    /// (maps_navigation, journey)
    func testDirectionsFromAppleParkLocation() throws {
        try RunOptions.requireMapsNavigation()
        try launchApp()
        let maps = try maps(.allow)
        addCleanup { try maps.endNavigation() }
        try maps.recenterAtApplePark()
        try maps.searchPlace(Self.bridgeQuery, expectedName: Self.bridge)
        try maps.openDirections()
        XCTAssertEqual(maps.waypoints(), ["My Location", Self.bridge])
        XCTAssertTrue(MapsPage.validSummary(try maps.routeSummary()))
        try maps.openSteps(to: Self.bridge)
    }

    // MARK: Diagnostics (opt-in)

    /// Key controls of Maps home still match. (diagnostic, locators)
    func testLocatorHealth() throws {
        try RunOptions.requireDiagnostics()
        try launchApp()
        _ = try maps()
        assertLocatorsFound([
            "Search field": app.element(MapsPage.search),
            "Home card": app.element(MapsPage.home),
            "Recenter button": app.element(MapsPage.recenter),
        ])
    }

    /// Every control on Maps home has an accessibility label. (diagnostic, accessibility)
    func testAccessibilityLabels() throws {
        try RunOptions.requireDiagnostics()
        try launchApp()
        _ = try maps()
        try assertLabelled()
    }
}
