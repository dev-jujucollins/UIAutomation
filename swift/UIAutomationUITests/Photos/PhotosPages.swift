import UIKit
import XCTest

/// The Photos Library tab's grid; each photo is an image labelled "Photo, <date>, <time>".
///
/// Labels use a narrow no-break space (U+202F) before AM/PM, and omit the year for
/// photos from the current year.
/// Port of src/uiautomation/pages/photos/photos_library.py.
@MainActor
struct PhotosLibrary {
    nonisolated static let bundleID = "com.apple.mobileslideshow"
    nonisolated static let launchTimeout: TimeInterval = 30
    nonisolated static let photoID = "PXGGridLayout-Info"

    let app: XCUIApplication

    var libraryNav: XCUIElement { app.element("PXCuratedLibraryUIView") }
    var libraryTab: XCUIElement { app.element("LibraryTab") }
    var collectionsTab: XCUIElement { app.element("CollectionsTab") }
    var searchTab: XCUIElement { app.element("SearchTab") }
    var librarySummary: XCUIElement {
        app.otherElements.matching(NSPredicate(format: "label BEGINSWITH %@", "Library, "))
            .firstMatch
    }
    var whatsNewTitle: XCUIElement { app.element("What’s New in Photos") }
    var whatsNewContinue: XCUIElement { app.buttons["Continue"].firstMatch }

    /// Get past What's New and permission prompts to a loaded library grid.
    func waitUntilReady() throws {
        try waitUntil(timeout: Self.launchTimeout, "Photos library not ready") {
            if try SystemPrompts.answer(in: app, context: "Photos") { return false }
            if whatsNewTitle.isVisible {
                if whatsNewContinue.isVisible { whatsNewContinue.tap() }
                return false
            }
            if !libraryNav.exists {
                if libraryTab.isVisible { libraryTab.tap() }
                return false
            }
            return librarySummary.exists
        }
    }

    /// Photos the library reports in its "Library, N Photos" summary.
    func photoCount() throws -> Int {
        let label = librarySummary.label
        let parts = label.split(separator: " ")
        guard parts.count == 3, parts[0] == "Library,", let count = Int(parts[1]),
              parts[2] == "Photo" || parts[2] == "Photos"
        else {
            throw PageError("Unexpected library summary: \(label)")
        }
        return count
    }

    func waitForCount(_ expected: Int) throws {
        try waitUntil("Library never reported \(expected) photos") {
            try photoCount() == expected
        }
    }

    /// Grid labels in display order (oldest first).
    func photoLabels() -> [String] {
        app.descendants(matching: .any).matching(identifier: Self.photoID)
            .allElementsBoundByIndex.map(\.label)
    }

    /// Require an unchanged baseline and one uniquely addressable addition.
    func newPhotoLabel(since before: [String]) -> String? {
        let after = photoLabels()
        let added = after.filter { !before.contains($0) }
        guard added.count == 1, let label = added.first,
              !label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              after.sorted() == (before + [label]).sorted()
        else { return nil }
        return label
    }

    /// Open a photo by its exact grid label.
    func openPhoto(_ label: String) throws -> PhotoViewer {
        let photo = app.firstElement(
            where: "identifier == %@ AND label == %@", Self.photoID, label)
        guard photo.waitForVisible() else { throw PageError("No photo labelled '\(label)'") }
        photo.tap()
        let viewer = PhotoViewer(app: app)
        try viewer.waitUntilReady()
        return viewer
    }
}

/// One-up photo viewer: one photo with its date ("October 9, 2009", or "Today") and actions.
/// Port of src/uiautomation/pages/photos/photo_viewer.py.
@MainActor
struct PhotoViewer {
    let app: XCUIApplication

    var navigationBar: XCUIElement { app.element("PUOneUpView") }
    var backButton: XCUIElement { app.buttons["BackButton"].firstMatch }
    var favorite: XCUIElement { app.element("PUOneUpBarButtonItemIdentifierFavorite") }
    var deleteButton: XCUIElement { app.element("PUOneUpBarButtonItemIdentifierTrashBin") }
    // "This photo will be deleted from the library. It will be in Recently Deleted for 30 days."
    var deleteConfirm: XCUIElement { app.buttons["Delete Photo"].firstMatch }

    func waitUntilReady() throws {
        guard navigationBar.waitForVisible(), favorite.waitForVisible() else {
            throw PageError("Photo viewer not ready")
        }
    }

    /// Whether the viewer header shows this exact text (a date, a time, or "Today").
    func showsText(_ label: String) -> Bool {
        app.staticTexts.matching(NSPredicate(format: "label == %@", label)).firstMatch
            .waitForVisible(timeout: 5)
    }

    /// Wait for the imported photo to render before changing the displayed image.
    func verifyStripes(_ colors: [UInt8]) throws {
        try waitUntil(timeout: 3, "Cannot verify the striped photo. Refusing to modify it.") {
            guard let image = XCUIScreen.main.screenshot().image.cgImage else { return false }
            return Self.matchesStripes(image, colors: colors)
        }
    }

    /// Sample each stripe on the center line of the aspect-fit image in sRGB.
    static func matchesStripes(_ image: CGImage, colors: [UInt8]) -> Bool {
        let width = image.width
        let size = min(width, image.height)
        let region = CGRect(x: 0, y: CGFloat(image.height / 2), width: CGFloat(width), height: 1)
        guard colors.count == 24, size >= 64,
              let row = image.cropping(to: region),
              let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                data: nil, width: width, height: 1, bitsPerComponent: 8, bytesPerRow: width * 4,
                space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue |
                    CGBitmapInfo.byteOrder32Big.rawValue)
        else { return false }
        context.draw(row, in: CGRect(x: 0, y: 0, width: CGFloat(width), height: 1))
        guard let bytes = context.data?.assumingMemoryBound(to: UInt8.self) else { return false }

        // The bitmap context owns the memory behind bytes.
        defer { withExtendedLifetime(context) {} }

        // Account for insets and small color shifts during rendering.
        for percent in stride(from: 100, through: 76, by: -2) {
            let span = Double(size) * Double(percent) / 100
            let matches = (0..<8).allSatisfy { stripe in
                let x = Int(Double(width) / 2 + (Double(stripe) - 3.5) * span / 8)
                return (0..<3).allSatisfy { channel in
                    abs(Int(bytes[x * 4 + channel]) - Int(colors[stripe * 3 + channel])) <= 20
                }
            }
            if matches { return true }
        }
        return false
    }

    var isFavorite: Bool { favorite.isOn }

    /// Tap Favorite once if needed and wait for the control to report the new state.
    func setFavorite(_ wanted: Bool) throws {
        if isFavorite != wanted { favorite.tap() }
        try waitUntil("Favorite never became \(wanted)") { isFavorite == wanted }
    }

    /// Delete and confirm. The photo moves to Recently Deleted, which needs a passcode.
    func delete() throws {
        deleteButton.tap()
        guard deleteConfirm.waitForVisible() else { throw PageError("No Delete Photo confirmation") }
        deleteConfirm.tap()
        try waitUntil("Delete Photo confirmation did not close") { !deleteConfirm.exists }
    }

    @discardableResult
    func goBack() throws -> PhotosLibrary {
        backButton.tap()
        let library = PhotosLibrary(app: app)
        try library.waitUntilReady()
        return library
    }
}
