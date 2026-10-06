import AppKit
import CoreGraphics
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision

/// `get_screenshot` (spec 9) and `get_screen_text` (Autm's eyes): ScreenCaptureKit -> image, then a
/// temp PNG and/or on-device OCR. Files are short-lived: cleared at launch and whenever they're
/// over a minute old.
nonisolated enum ScreenCapture {
    static var folder: URL { FileManager.default.temporaryDirectory.appendingPathComponent("autm-shots", isDirectory: true) }

    struct Shot {
        let image: CGImage
        let frame: CGRect          // where it is on screen: global points, top-left origin
        let app: String            // bundle id of the window's app ("" for the whole screen)
    }

    /// The PNG and where it is on screen (global points), so the backend can map its pixels back.
    static func capture(target: ScreenshotTarget, scale: Double) async throws -> Screenshot {
        let s = try await shot(target: target, scale: scale)
        return Screenshot(path: try write(s.image), frame: [s.frame.minX, s.frame.minY, s.frame.width, s.frame.height])
    }

    /// Eyes: read the front window (or screen) with Vision's text recognizer. Each item is placed
    /// in global screen points, so the agent can click it directly.
    static func text(target: ScreenshotTarget, keepImage: Bool) async throws -> ScreenText {
        let s = try await shot(target: target, scale: 1)
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = true
        request.minimumTextHeight = 0.008
        try VNImageRequestHandler(cgImage: s.image).perform([request])
        let items: [ScreenTextItem] = (request.results ?? []).compactMap { obs in
            guard let top = obs.topCandidates(1).first, !top.string.trimmingCharacters(in: .whitespaces).isEmpty
            else { return nil }
            let b = obs.boundingBox                       // normalized, bottom-left origin
            return ScreenTextItem(text: top.string,
                                  x: s.frame.minX + b.minX * s.frame.width,
                                  y: s.frame.minY + (1 - b.maxY) * s.frame.height,
                                  w: b.width * s.frame.width,
                                  h: b.height * s.frame.height,
                                  confidence: Double(top.confidence))
        }
        let path = keepImage ? try write(s.image) : nil
        return ScreenText(app: s.app, items: items, path: path)
    }

    /// The accurate text recognizer loads its model on first use (~25 s); after that a window takes
    /// ~0.1 s. Run it once at launch, in the background, so the first "what's on my screen" is fast.
    static func warmUpOCR() {
        let size = CGSize(width: 240, height: 48)
        let image = NSImage(size: size, flipped: false) { rect in
            NSColor.white.setFill(); rect.fill()
            ("Autm warm up" as NSString).draw(at: CGPoint(x: 8, y: 12),
                                               withAttributes: [.font: NSFont.systemFont(ofSize: 22)])
            return true
        }
        guard let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        let t = Date()
        try? VNImageRequestHandler(cgImage: cg).perform([request])
        NSLog("eyes: text recognizer ready in %.1fs", Date().timeIntervalSince(t))
    }

    static func shot(target: ScreenshotTarget, scale: Double) async throws -> Shot {
        // ask ScreenCaptureKit itself: CGPreflight stays "no" until a relaunch even after you allow it
        let content: SCShareableContent
        do {
            content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        } catch {
            throw Actions.Failure(code: .permissionDenied, message: "Screen Recording isn't allowed for Autm")
        }
        let filter: SCContentFilter
        let frame: CGRect
        var app = ""
        switch target {
        case .window:
            let front = NSWorkspace.shared.frontmostApplication
            guard let window = content.windows.first(where: {
                $0.owningApplication?.processID == front?.processIdentifier && $0.windowLayer == 0 && $0.isOnScreen
            }) else {
                throw Actions.Failure(code: .appNotFound, message: "no on-screen window for the frontmost app")
            }
            filter = SCContentFilter(desktopIndependentWindow: window)
            frame = window.frame
            app = front?.bundleIdentifier ?? ""
        case .screen:
            guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else {
                throw Actions.Failure(code: .appNotFound, message: "no display")
            }
            // leave Autm's own notch out of what it sees
            let own = content.windows.filter { $0.owningApplication?.processID == ProcessInfo.processInfo.processIdentifier }
            filter = SCContentFilter(display: display, excludingWindows: own)
            frame = display.frame
        }

        let config = SCStreamConfiguration()
        let factor = CGFloat(filter.pointPixelScale) * CGFloat(min(max(scale, 0.1), 2))
        config.width = max(1, Int(filter.contentRect.width * factor))
        config.height = max(1, Int(filter.contentRect.height * factor))
        config.showsCursor = false
        let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        return Shot(image: image, frame: frame, app: app)
    }

    private static func write(_ image: CGImage) throws -> String {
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
