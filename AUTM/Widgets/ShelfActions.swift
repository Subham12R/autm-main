import AppKit
import AVFoundation
import ImageIO
import Observation
import PDFKit
import UniformTypeIdentifiers

/// What the Shelf can do to the files on it: zip them, convert images (JPEG, PNG, HEIC, TIFF, PDF) and
/// videos (MP4). Results are saved next to the originals and put on the Shelf. One job at a time,
/// with progress and Cancel.
@Observable
final class ShelfActions {
    enum Format: String, CaseIterable, Identifiable {
        case jpeg = "JPEG", png = "PNG", webp = "WebP", heic = "HEIC", avif = "AVIF", gif = "GIF", tiff = "TIFF",
             pdf = "PDF", mp4 = "MP4", mov = "MOV"
        var id: String { rawValue }
        var ext: String { rawValue.lowercased().replacingOccurrences(of: "jpeg", with: "jpg") }
        var symbol: String {
            switch self {
            case .pdf: "doc.richtext"
            case .mp4, .mov: "film"
            case .gif: "photo.stack"
            case .webp, .avif: "globe"
            default: "photo"
            }
        }
        var uti: UTType? {
            switch self {
            case .jpeg: .jpeg
            case .png: .png
            case .webp: .webP
            case .heic: .heic
            case .avif: UTType("public.avif")
            case .gif: .gif
            case .tiff: .tiff
            case .pdf: .pdf
            case .mp4: .mpeg4Movie
            case .mov: .quickTimeMovie
            }
        }
        /// What it's good for, under the button.
        var hint: String {
            switch self {
            case .jpeg: "Photos, small"
            case .png: "Lossless"
            case .webp: "For the web"
            case .heic: "Apple, smallest"
            case .avif: "Modern web"
            case .gif: "Everywhere"
            case .tiff: "Print"
            case .pdf: "A document"
            case .mp4: "Plays anywhere"
            case .mov: "QuickTime"
            }
        }
        /// WebP is written by `cwebp` (ImageIO can read WebP but not write it): `brew install webp`.
        var available: Bool { self != .webp || ShelfActions.cwebp != nil }
    }

    static let cwebp: String? = ["/opt/homebrew/bin/cwebp", "/usr/local/bin/cwebp"]
        .first { FileManager.default.isExecutableFile(atPath: $0) }

    struct Job: Equatable {
        var title: String          // "Converting to JPEG"
        var detail: String         // "Lyre.png"
        var progress: Double?      // nil: indeterminate
    }

    private(set) var job: Job?
    /// Dropped on Convert: these wait for you to pick a format (the Shelf shows the picker).
    var choosing: [URL]?
    private(set) var lastError: String?
    /// What just finished ("Saved Lyre.jpg next to the original"), shown for a moment.
    private(set) var lastDone: String?
    @ObservationIgnored private var doneTask: Task<Void, Never>?

    private func fail(_ message: String) {
        lastError = message
        ActivityCenter.shared.show(ActivityBanner(symbol: "exclamationmark.triangle.fill", tint: .rose, title: message,
                                                  subtitle: "Nothing was changed", seconds: 4))
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(4))
            self?.lastError = nil
        }
    }

    private func finished(_ message: String, file: URL? = nil, detail: String = "Saved next to the original") {
        if let file {                                    // the closed notch says it, with Show in Finder
            ActivityCenter.shared.show(ActivityBanner(symbol: "checkmark.circle.fill", tint: .blue, title: file.lastPathComponent,
                                                      subtitle: detail, accessory: .reveal(file), seconds: 4))
        }
        lastDone = message
        doneTask?.cancel()
        doneTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(3))
            guard !Task.isCancelled else { return }
            self?.lastDone = nil
        }
    }
    @ObservationIgnored private var task: Task<Void, Never>?
    @ObservationIgnored private var export: AVAssetExportSession?

    let shelf: ShelfStore
    init(shelf: ShelfStore) { self.shelf = shelf }

    /// Formats that make sense for these files (images: the image formats and PDF; videos: MP4).
    static func formats(for urls: [URL]) -> [Format] {
        let types = urls.compactMap { UTType(filenameExtension: $0.pathExtension) }
        guard !types.isEmpty else { return [] }
        if types.allSatisfy({ $0.conforms(to: .image) }) {
            return [.jpeg, .png, .webp, .heic, .avif, .gif, .tiff, .pdf].filter { f in !types.allSatisfy { $0 == f.uti } }
        }
        if types.allSatisfy({ $0.conforms(to: .movie) || $0.conforms(to: .audiovisualContent) }) {
            return [.mp4, .mov].filter { f in !types.allSatisfy { $0 == f.uti } }
        }
        return []
    }

    /// A job that isn't the Shelf's own (AirDrop sending): shown the same way, nil when it's over.
    func external(_ job: Job?) {
        self.job = job
    }

    func cancel() {
        task?.cancel()
        export?.cancelExport()
        job = nil
    }

    // MARK: Zip

    func zip(_ urls: [URL]) {
        guard !urls.isEmpty else { return }
        let name = urls.count == 1 ? urls[0].deletingPathExtension().lastPathComponent : "Archive"
        let out = Self.free(urls[0].deletingLastPathComponent().appendingPathComponent("\(name).zip"))
        job = Job(title: "Compressing", detail: urls.count == 1 ? urls[0].lastPathComponent : "\(urls.count) items", progress: nil)
        task = Task { [weak self] in
            let ok: Bool
            if urls.count == 1 {
                ok = await Self.run("/usr/bin/ditto", ["-c", "-k", "--sequesterRsrc", "--keepParent", urls[0].path, out.path])
            } else {
                // from the shared folder, so the archive keeps names (not full paths)
                let parent = urls[0].deletingLastPathComponent()
                let same = urls.allSatisfy { $0.deletingLastPathComponent() == parent }
                ok = same ? await Self.run("/usr/bin/zip", ["-r", "-q", out.path] + urls.map(\.lastPathComponent), cwd: parent)
                    : await Self.run("/usr/bin/zip", ["-r", "-q", "-j", out.path] + urls.map(\.path))
            }
            await MainActor.run {
                guard let self, !Task.isCancelled else { return }
                self.job = nil
                if ok {
                    self.shelf.addFile(out)
                    self.finished("Saved \(out.lastPathComponent)", file: out, detail: "Zipped · next to the original")
                } else {
                    self.fail("Couldn't make the zip")
                }
            }
        }
    }

    // MARK: Convert

    func convert(_ urls: [URL], to format: Format) {
        guard !urls.isEmpty else { return }
        job = Job(title: "Converting to \(format.rawValue)", detail: urls.count == 1 ? urls[0].lastPathComponent : "\(urls.count) files",
                  progress: 0)
        task = Task { [weak self] in
            var made: [URL] = []
            if format == .pdf, urls.count > 1 {                // several images: one PDF, a page each
                let out = Self.free(urls[0].deletingLastPathComponent().appendingPathComponent("Images.pdf"))
                if Self.pdf(urls, to: out) { made.append(out) }
            } else {
                for (i, url) in urls.enumerated() {
                    guard !Task.isCancelled else { break }
                    let out = Self.free(url.deletingPathExtension().appendingPathExtension(format.ext))
                    let ok: Bool
                    switch format {
                    case .mp4, .mov: ok = await self?.video(url, to: out, as: format == .mov ? .mov : .mp4, index: i, of: urls.count) ?? false
                    case .pdf: ok = Self.pdf([url], to: out)
                    case .webp: ok = await Self.webp(url, to: out)
                    default: ok = Self.image(url, to: out, as: format)
                    }
                    if ok { made.append(out) }
                    await MainActor.run { self?.job?.progress = Double(i + 1) / Double(urls.count) }
                }
            }
            await MainActor.run {
                guard let self else { return }
                self.job = nil
                for url in made { self.shelf.addFile(url) }
                if made.isEmpty && !Task.isCancelled { self.fail("Couldn't convert to \(format.rawValue)") }
                if let first = made.first {
                    self.finished(made.count == 1 ? "Saved \(first.lastPathComponent)" : "Saved \(made.count) \(format.rawValue) files",
                                  file: first, detail: made.count == 1 ? "Converted to \(format.rawValue)" : "\(made.count) files converted to \(format.rawValue)")
                }
            }
        }
    }

    private static func image(_ src: URL, to out: URL, as format: Format) -> Bool {
        guard let uti = format.uti, let source = CGImageSourceCreateWithURL(src as CFURL, nil),
              let dest = CGImageDestinationCreateWithURL(out as CFURL, uti.identifier as CFString, 1, nil) else { return false }
        let opts: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: 0.88]
        CGImageDestinationAddImageFromSource(dest, source, 0, opts as CFDictionary)
        return CGImageDestinationFinalize(dest)
    }

    private static func pdf(_ images: [URL], to out: URL) -> Bool {
        let doc = PDFDocument()
        for url in images {
            guard let img = NSImage(contentsOf: url), let page = PDFPage(image: img) else { continue }
            doc.insert(page, at: doc.pageCount)
        }
        return doc.pageCount > 0 && doc.write(to: out)
    }

    /// WebP through cwebp, which reads PNG, JPEG and TIFF: anything else goes through a PNG first.
    private static func webp(_ src: URL, to out: URL) async -> Bool {
        guard let cwebp else { return false }
        var input = src
        var temp: URL?
        if !["png", "jpg", "jpeg", "tif", "tiff"].contains(src.pathExtension.lowercased()) {
            let t = FileManager.default.temporaryDirectory.appendingPathComponent("autm-\(UUID().uuidString).png")
            guard image(src, to: t, as: .png) else { return false }
            input = t
            temp = t
        }
        defer { if let temp { try? FileManager.default.removeItem(at: temp) } }
        return await run(cwebp, ["-quiet", "-q", "88", "-metadata", "icc", input.path, "-o", out.path])
    }

    private func video(_ src: URL, to out: URL, as type: AVFileType, index: Int, of count: Int) async -> Bool {
        let asset = AVURLAsset(url: src)
        guard let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetHighestQuality) else { return false }
        session.outputURL = out
        session.outputFileType = type
        await MainActor.run { export = session }
        let poll = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(300))
                let p = Double(session.progress)
                await MainActor.run { self?.job?.progress = (Double(index) + p) / Double(count) }
            }
        }
        await session.export()
        poll.cancel()
        return session.status == .completed
    }

    // MARK: Helpers

    private static func run(_ tool: String, _ args: [String], cwd: URL? = nil) async -> Bool {
        await withCheckedContinuation { cont in
            let p = Process()
            p.executableURL = URL(fileURLWithPath: tool)
            p.arguments = args
            if let cwd { p.currentDirectoryURL = cwd }
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
            p.terminationHandler = { cont.resume(returning: $0.terminationStatus == 0) }
            do { try p.run() } catch { cont.resume(returning: false) }
        }
    }

    /// `name.ext`, or `name 2.ext` if that's taken.
    static func free(_ url: URL) -> URL {
        let fm = FileManager.default
        guard fm.fileExists(atPath: url.path) else { return url }
        let base = url.deletingPathExtension().lastPathComponent, ext = url.pathExtension
        for n in 2...999 {
            let u = url.deletingLastPathComponent().appendingPathComponent("\(base) \(n)").appendingPathExtension(ext)
            if !fm.fileExists(atPath: u.path) { return u }
        }
        return url
    }
}
