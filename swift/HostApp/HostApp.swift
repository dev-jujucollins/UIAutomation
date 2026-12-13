import Photos
import SwiftUI
import UIKit

/// Host app for the UI tests. The tests drive Apple's system apps by bundle ID; this app
/// only does the host-side jobs a UI test cannot do itself.
///
/// Launched with `-UIAutomationImportPhoto` and eight RGB triplets, it adds a striped PNG to the
/// Photos library (the Python suite uses `simctl addmedia` for this) and reports the
/// outcome in the "HostApp.status" label: "imported", "denied", or "failed: <reason>".
@main
struct HostApp: App {
    var body: some Scene {
        WindowGroup {
            StatusView()
        }
    }
}

private struct StatusView: View {
    @State private var status = "idle"

    var body: some View {
        Text(status)
            .accessibilityIdentifier("HostApp.status")
            .task {
                guard let request = UserDefaults.standard.string(forKey: "UIAutomationImportPhoto")
                else { return }
                status = "importing"
                status = await PhotoImporter.importStripes(request)
            }
    }
}

private enum PhotoImporter {
    /// A square PNG with eight random stripes and no EXIF data.
    static func importStripes(_ rgb: String) async -> String {
        let parts = rgb.split(separator: ",").compactMap { UInt8($0) }
        guard parts.count == 24 else { return "failed: expected eight RGB colors" }

        let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        guard status == .authorized || status == .limited else { return "denied" }

        let size = CGSize(width: 512, height: 512)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: size, format: format).image { context in
            for stripe in 0..<8 {
                let start = stripe * 3
                UIColor(
                    red: CGFloat(parts[start]) / 255,
                    green: CGFloat(parts[start + 1]) / 255,
                    blue: CGFloat(parts[start + 2]) / 255,
                    alpha: 1
                ).setFill()
                context.fill(CGRect(x: CGFloat(stripe) * 64, y: 0, width: 64, height: 512))
            }
        }
        guard let data = image.pngData() else { return "failed: could not encode PNG" }

        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            return "imported"
        } catch {
            return "failed: \(error.localizedDescription)"
        }
    }
}
