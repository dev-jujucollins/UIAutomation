import XCTest

/// Photos library and viewer on the simulator's sample photos, plus one imported photo.
/// Port of tests/integration/test_photos.py.
final class PhotosTests: SystemAppTestCase {
    override class var bundleID: String { PhotosLibrary.bundleID }

    private var library: PhotosLibrary!

    override func didLaunch() throws {
        library = PhotosLibrary(app: app)
        try library.waitUntilReady()
    }

    /// "Photo, October 09, 2009, 2:09 PM" -> the viewer's "October 9, 2009".
    static func viewerDate(fromGridLabel label: String) throws -> String {
        let parts = label.components(separatedBy: ", ")
        let parser = DateFormatter()
        parser.locale = Locale(identifier: "en_US_POSIX")
        parser.dateFormat = "MMMM dd, yyyy"
        guard parts.count >= 3, let date = parser.date(from: "\(parts[1]), \(parts[2])") else {
            throw PageError("Unexpected photo label: \(label)")
        }
        parser.dateFormat = "MMMM d, yyyy"
        return parser.string(from: date)
    }

    /// The open grid does not pick up imports; a relaunch reloads the library.
    private func relaunchedLibrary() throws -> PhotosLibrary {
        relaunch()
        try library.waitUntilReady()
        return library
    }

    /// Photos reaches its Library grid past What's New and permission prompts. (smoke)
    func testPhotosLibraryIsReady() throws {
        try launchApp()
        XCTAssertEqual(try library.photoCount(), library.photoLabels().count)
    }

    /// A sample photo opens in the viewer with its capture date; Back returns. (journey)
    func testOpenPhotoShowsItsDateAndReturns() throws {
        try launchApp()
        // Three separators means the label has a year, so the photo is not from this year.
        let dated = library.photoLabels().filter { $0.components(separatedBy: ", ").count >= 4 }
        let first = try XCTUnwrap(dated.first, "Expected the simulator's sample photos")
        let viewer = try library.openPhoto(first)
        XCTAssertTrue(viewer.showsText(try Self.viewerDate(fromGridLabel: first)))
        try viewer.goBack()
    }

    /// An imported photo appears, toggles Favorite, and leaves the library when deleted.
    ///
    /// Deleted photos stay in Recently Deleted for 30 days; that album needs a passcode,
    /// so tests cannot empty it. Run this only on a disposable simulator.
    /// (lifecycle, regression)
    func testImportedPhotoFavoriteAndDelete() throws {
        try RunOptions.requireLifecycle()
        try launchApp()
        let beforeLabels = library.photoLabels()
        let before = try library.photoCount()
        let colors = (0..<24).map { _ in UInt8.random(in: .min ... .max) }
        var owned: String?

        // Labels have only minute precision. Verify the image again even during cleanup.
        addCleanup {
            guard let owned else { return }
            let library = try self.relaunchedLibrary()
            guard library.newPhotoLabel(since: beforeLabels) == owned else { return }
            let viewer = try library.openPhoto(owned)
            try viewer.verifyStripes(colors)
            try viewer.delete()
        }

        try HostAppHelper.importPhoto(colors: colors)
        try relaunchedLibrary().waitForCount(before + 1)
        guard let candidate = library.newPhotoLabel(since: beforeLabels) else {
            throw PageError("Cannot identify one new photo unambiguously")
        }
        let viewer = try library.openPhoto(candidate)
        XCTAssertTrue(viewer.showsText("Today"))
        try viewer.verifyStripes(colors)
        owned = candidate
        try viewer.setFavorite(true)
        try viewer.verifyStripes(colors)
        try viewer.setFavorite(false)
        try viewer.verifyStripes(colors)
        try viewer.delete()
        owned = nil
        try viewer.goBack()
        try relaunchedLibrary().waitForCount(before)
        XCTAssertFalse(library.photoLabels().contains(candidate))
    }

    // MARK: Diagnostics (opt-in)

    /// Key controls of this screen still match. (diagnostic, locators)
    func testLocatorHealth() throws {
        try RunOptions.requireDiagnostics()
        try launchApp()
        assertLocatorsFound([
            "Library view": library.libraryNav,
            "Library tab": library.libraryTab,
            "Collections tab": library.collectionsTab,
            "Search tab": library.searchTab,
        ])
    }

    /// Every control on this screen has an accessibility label. (diagnostic, accessibility)
    func testAccessibilityLabels() throws {
        try RunOptions.requireDiagnostics()
        try launchApp()
        try assertLabelled()
    }
}
