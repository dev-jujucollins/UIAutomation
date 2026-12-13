import XCTest

/// Opt-in switches, read from the test runner's environment.
///
/// Use ./run-tests.sh --device Disposable --lifecycle to select a writable simulator.
/// `uiautomation swift` and run-tests.sh set them from --lifecycle, --maps-navigation and
/// --diagnostics, the same options as the Python suite.
enum RunOptions {
    static let lifecycle = "UIAUTOMATION_RUN_LIFECYCLE"
    static let mapsNavigation = "UIAUTOMATION_RUN_MAPS_NAVIGATION"
    static let diagnostics = "UIAUTOMATION_RUN_DIAGNOSTICS"
    static let explicitSimulator = "UIAUTOMATION_EXPLICIT_SIMULATOR"

    static func isEnabled(_ name: String) -> Bool {
        let value = ProcessInfo.processInfo.environment[name]?.lowercased() ?? ""
        return ["1", "true", "yes"].contains(value)
    }

    static var isSimulator: Bool {
        #if targetEnvironment(simulator)
        return true
        #else
        return false
        #endif
    }

    /// Skip unless the run opted in to tests that save and delete their own app data.
    static func requireLifecycle() throws {
        try XCTSkipUnless(isEnabled(lifecycle), "Owned-data tests need --lifecycle (\(lifecycle)=1)")
        try XCTSkipUnless(isSimulator, "Owned-data lifecycle tests require a simulator")
        try XCTSkipUnless(isEnabled(explicitSimulator), "Select a simulator with --device or --udid")
    }

    /// Skip unless the run opted in to starting Maps turn-by-turn guidance.
    static func requireMapsNavigation() throws {
        try XCTSkipUnless(
            isEnabled(mapsNavigation), "Maps navigation test needs --maps-navigation (\(mapsNavigation)=1)")
        try XCTSkipUnless(isSimulator, "Maps navigation test requires a simulator")
        try XCTSkipUnless(isEnabled(explicitSimulator), "Select a simulator with --device or --udid")
    }

    /// Skip unless the run opted in to environment-dependent diagnostics.
    static func requireDiagnostics() throws {
        try XCTSkipUnless(isEnabled(diagnostics), "Diagnostics need --diagnostics (\(diagnostics)=1)")
    }

    static func requireSimulator(_ reason: String) throws {
        try XCTSkipUnless(isSimulator, reason)
    }
}
