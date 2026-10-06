import AppKit
import Observation
import UniformTypeIdentifiers

/// The Shelf: things you dragged onto the notch (files, images, links, text), kept until you take
/// them out or remove them. Files stay where they are (only their place is remembered) unless they
/// live somewhere temporary, then a copy is kept in `<data>/shelf/`. Images and text dropped without
/// a file are saved there too. Nothing leaves this Mac.
@Observable
final class ShelfStore {
    struct Item: Codable, Identifiable, Equatable {
        enum Kind: String, Codable { case file, link, text }
        var id = UUID()
        let kind: Kind
        let value: String                 // path, URL string, or the text
        let added: Date

        var url: URL? {
            switch kind {
            case .file: URL(fileURLWithPath: value)
            case .link: URL(string: value)
            case .text: nil
            }
        }

        var title: String {
            switch kind {
            case .file: (value as NSString).lastPathComponent
            case .link: URL(string: value)?.host() ?? value
            case .text: value.split(separator: "\n").first.map(String.init) ?? value
            }
        }

        var exists: Bool { kind != .file || FileManager.default.fileExists(atPath: value) }
    }

    private(set) var items: [Item] = []
    private static var folder: URL { AppFiles.url("shelf") }
    private static var index: URL { folder.appendingPathComponent("shelf.json") }
    static let limit = 40

    init() {
        if let data = try? Data(contentsOf: Self.index),
           let saved = try? JSONDecoder().decode([Item].self, from: data) {
            items = saved.filter(\.exists)
        }
    }

    // MARK: Adding

    /// Everything in a drop, as providers from SwiftUI's `onDrop`.
    func add(_ providers: [NSItemProvider]) {
        for p in providers {
            if p.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
                _ = p.loadObject(ofClass: URL.self) { url, _ in
                    guard let url else { return }
                    Task { @MainActor in self.addFile(url) }
                }
            } else if p.canLoadObject(ofClass: URL.self) {
                _ = p.loadObject(ofClass: URL.self) { url, _ in
                    guard let url else { return }
                    Task { @MainActor in self.insert(.init(kind: .link, value: url.absoluteString, added: .now)) }
                }
            } else if p.canLoadObject(ofClass: NSImage.self) {
                _ = p.loadObject(ofClass: NSImage.self) { image, _ in
                    guard let image = image as? NSImage, let png = Self.png(image) else { return }
                    Task { @MainActor in self.addData(png, name: "Image \(Self.stamp()).png") }
                }
            } else if p.canLoadObject(ofClass: String.self) {
                _ = p.loadObject(ofClass: String.self) { text, _ in
                    guard let text, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
                    Task { @MainActor in
                        if let u = URL(string: text), u.scheme?.hasPrefix("http") == true, !text.contains(" ") {
                            self.insert(.init(kind: .link, value: text, added: .now))
                        } else {
                            self.insert(.init(kind: .text, value: text, added: .now))
                        }
                    }
                }
            }
        }
    }

    /// A file that will still be there in a minute: screenshots' floating thumbnails and downloads in progress
    /// live in temporary folders that macOS empties as soon as the drag ends, so those are copied to the Shelf's
    /// folder first (AirDrop, Zip and Convert need the file to stay put).
    static func stable(_ url: URL) -> URL {
        guard isTemporary(url) else { return url }
        let copy = free(folder.appendingPathComponent(url.lastPathComponent))
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return (try? FileManager.default.copyItem(at: url, to: copy)) != nil ? copy : url
    }

    /// An image dragged without a file (from a browser, a chat): saved as a PNG in the Shelf's folder.
    static func save(_ image: NSImage) -> URL? {
        guard let data = png(image) else { return nil }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let url = free(folder.appendingPathComponent("Image \(stamp()).png"))
        return (try? data.write(to: url)) != nil ? url : nil
    }

    func addFile(_ url: URL) {
        var path = url.path
        if Self.isTemporary(url) {                               // screenshots' floating thumbnails, downloads in progress
            let copy = Self.free(Self.folder.appendingPathComponent(url.lastPathComponent))
            try? FileManager.default.createDirectory(at: Self.folder, withIntermediateDirectories: true)
            if (try? FileManager.default.copyItem(at: url, to: copy)) != nil { path = copy.path }
        }
        insert(.init(kind: .file, value: path, added: .now))
    }

    func addText(_ text: String) {
        insert(.init(kind: .text, value: text, added: .now))
    }

    private func addData(_ data: Data, name: String) {
        try? FileManager.default.createDirectory(at: Self.folder, withIntermediateDirectories: true)
        let url = Self.free(Self.folder.appendingPathComponent(name))
        guard (try? data.write(to: url)) != nil else { return }
        insert(.init(kind: .file, value: url.path, added: .now))
    }

    private func insert(_ item: Item) {
        items.removeAll { $0.kind == item.kind && $0.value == item.value }
        items.insert(item, at: 0)
        while items.count > Self.limit { drop(items.removeLast()) }
        save()
    }

    // MARK: Removing

    func remove(_ id: Item.ID) {
        guard let i = items.firstIndex(where: { $0.id == id }) else { return }
        drop(items.remove(at: i))
        save()
    }

    func clear() {
        items.forEach(drop)
        items = []
        save()
    }

    /// A copy the shelf made is deleted with its item; your own files never are.
    private func drop(_ item: Item) {
        guard item.kind == .file, item.value.hasPrefix(Self.folder.path) else { return }
        try? FileManager.default.removeItem(atPath: item.value)
    }

    // MARK: Using

    /// What dragging an item out of the shelf carries.
    func provider(for item: Item) -> NSItemProvider {
        switch item.kind {
        case .file: NSItemProvider(contentsOf: URL(fileURLWithPath: item.value)) ?? NSItemProvider()
        case .link: URL(string: item.value).map { NSItemProvider(object: $0 as NSURL) } ?? NSItemProvider()
        case .text: NSItemProvider(object: item.value as NSString)
        }
    }

    func copy(_ item: Item) {
        let pb = NSPasteboard.general
        pb.clearContents()
        switch item.kind {
        case .file: pb.writeObjects([URL(fileURLWithPath: item.value) as NSURL])
        case .link, .text: pb.setString(item.value, forType: .string)
        }
    }

    func open(_ item: Item) {
        guard let url = item.url else { return copy(item) }
        NSWorkspace.shared.open(url)
    }

    func reveal(_ item: Item) {
        guard item.kind == .file else { return }
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: item.value)])
    }

    func share(_ item: Item, from view: NSView?) {
        let thing: Any = item.url ?? item.value
        let picker = NSSharingServicePicker(items: [thing])
        if let view { picker.show(relativeTo: view.bounds, of: view, preferredEdge: .minY) }
    }

    func airDrop(_ item: Item) {
        Self.airDrop([item.url ?? item.value])
    }

    static func airDrop(_ items: [Any]) {
        AirDropSender.shared.send(items)
    }

    // MARK: Helpers

    private func save() {
        try? FileManager.default.createDirectory(at: Self.folder, withIntermediateDirectories: true)
        if let data = try? JSONEncoder().encode(items) { try? data.write(to: Self.index, options: .atomic) }
    }

    private static func isTemporary(_ url: URL) -> Bool {
        let p = url.resolvingSymlinksInPath().path
        return p.hasPrefix(FileManager.default.temporaryDirectory.resolvingSymlinksInPath().path)
            || p.hasPrefix("/private/var/folders") || p.hasPrefix("/tmp") || p.hasPrefix("/private/tmp")
            || p.contains("/Library/Caches/")
    }

    private static func free(_ url: URL) -> URL {
        var candidate = url
        var n = 2
        while FileManager.default.fileExists(atPath: candidate.path) {
            let base = url.deletingPathExtension().lastPathComponent
            candidate = url.deletingLastPathComponent().appendingPathComponent("\(base) \(n)").appendingPathExtension(url.pathExtension)
            n += 1
        }
        return candidate
    }

    private static func png(_ image: NSImage) -> Data? {
        guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff) else { return nil }
        return rep.representation(using: .png, properties: [:])
    }

    private static func stamp() -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH.mm.ss"
        return f.string(from: .now)
    }
}
