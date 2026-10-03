import AppKit
import CoreGraphics
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

/// `get_screenshot` (spec 9): ScreenCaptureKit -> temp PNG. Files are short-lived: cleared at
/// launch and whenever they're over a minute old.
nonisolated enum ScreenCapture {
    static var folder: URL { FileManager.default.temporaryDirectory.appendingPathComponent("autm-shots", isDirectory: true) }

    static func capture(target: ScreenshotTarget, scale: Double) async throws -> String {
        guard CGPreflightScreenCaptureAccess() else {
            throw Actions.Failure(code: .permissionDenied, message: "Screen Recording isn't allowed for Autm")
        }
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        let filter: SCContentFilter
        switch target {
        case .window:
            let pid = NSWorkspace.shared.frontmostApplication?.processIdentifier
            guard let window = content.windows.first(where: {
                $0.owningApplication?.processID == pid && $0.windowLayer == 0 && $0.isOnScreen
            }) else {
                throw Actions.Failure(code: .appNotFound, message: "no on-screen window for the frontmost app")
            }
            filter = SCContentFilter(desktopIndependentWindow: window)
        case .screen:
            guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else {
                throw Actions.Failure(code: .appNotFound, message: "no display")
            }
            filter = SCContentFilter(display: display, excludingWindows: [])
        }

        let config = SCStreamConfiguration()
        let factor = CGFloat(filter.pointPixelScale) * CGFloat(min(max(scale, 0.1), 2))
        config.width = max(1, Int(filter.contentRect.width * factor))
        config.height = max(1, Int(filter.contentRect.height * factor))
        config.showsCursor = false
        let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)

        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        prune(olderThan: 60)
        let url = folder.appendingPathComponent("\(UUID().uuidString).png")
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else {
            throw Actions.Failure(code: .invalidArgs, message: "couldn't write screenshot")
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw Actions.Failure(code: .invalidArgs, message: "couldn't write screenshot")
        }
        return url.path
    }

    static func clearAll() {
        try? FileManager.default.removeItem(at: folder)
    }

    private static func prune(olderThan seconds: TimeInterval) {
        let fm = FileManager.default
        guard let files = try? fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.creationDateKey]) else { return }
        for file in files {
            let created = (try? file.resourceValues(forKeys: [.creationDateKey]).creationDate) ?? .distantPast
            if Date().timeIntervalSince(created) > seconds { try? fm.removeItem(at: file) }
        }
    }
}
