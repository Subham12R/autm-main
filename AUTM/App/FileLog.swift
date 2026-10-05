import Foundation

/// The app's own events in a file that lasts: `<data>/logs/app.log` (5 MB x 5), next to the backend's
/// `autm.log`. What you said, connects and errors, approvals, permission changes, recording. The
/// macOS log keeps info lines for minutes; this keeps every test round reviewable
/// (`python -m autm.learn.review`). Thread-safe; writes on a background queue.
nonisolated enum FileLog {
    private static let queue = DispatchQueue(label: "autm.filelog", qos: .utility)
    private static let maxBytes = 5 * 1024 * 1024
    private static let keep = 5
    private static let stamp: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
        return f
    }()

    static var folder: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Autm/logs", isDirectory: true)
    }

    static func write(_ category: String, _ message: String) {
        let line = "\(stamp.string(from: .now)) \(category): \(message)\n"
        queue.async {
            let fm = FileManager.default
            try? fm.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent("app.log")
            if let size = (try? fm.attributesOfItem(atPath: url.path)[.size]) as? Int, size > maxBytes { rotate(url) }
            if let handle = try? FileHandle(forWritingTo: url) {
                handle.seekToEndOfFile()
                handle.write(Data(line.utf8))
                try? handle.close()
            } else {
                try? Data(line.utf8).write(to: url)
            }
        }
    }

    private static func rotate(_ url: URL) {
        let fm = FileManager.default
        let path = { (n: Int) in url.deletingLastPathComponent().appendingPathComponent("app.log.\(n)") }
        try? fm.removeItem(at: path(keep))
        for n in stride(from: keep - 1, through: 1, by: -1) { try? fm.moveItem(at: path(n), to: path(n + 1)) }
        try? fm.moveItem(at: url, to: path(1))
    }
}
