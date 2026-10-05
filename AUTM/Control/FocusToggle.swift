import AppKit
import Observation

/// Do Not Disturb from the notch. macOS has no public switch for Focus, so it runs your Shortcuts named
/// "Do Not Disturb On" / "Do Not Disturb Off" (each one a single Set Focus action) — the same ones Autm's
/// voice command uses. Whether a Focus is on is read from macOS (with Full Disk Access); otherwise
/// Autm remembers what it last set.
@Observable
final class FocusToggle {
    static let shared = FocusToggle()

    enum Problem: Equatable { case noShortcuts, failed }

    private(set) var busy = false
    private(set) var problem: Problem?
    /// What Autm last set, for when macOS's own record can't be read.
    private(set) var lastSet: Bool?

    /// On: what macOS says, else what Autm last set.
    var isOn: Bool { ActivityCenter.shared.focus != nil || (ActivityCenter.shared.focus == nil && lastSet == true && !readable) }
    var name: String { ActivityCenter.shared.focus ?? "Do Not Disturb" }
    /// Autm can see macOS's Focus record (Full Disk Access).
    var readable: Bool {
        FileManager.default.isReadableFile(atPath: FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/DoNotDisturb/DB/Assertions.json").path)
    }

    func toggle() { set(!isOn) }

    func set(_ on: Bool) {
        guard !busy else { return }
        busy = true
        problem = nil
        Task {
            let result = await Self.run(on ? "Do Not Disturb On" : "Do Not Disturb Off")
            busy = false
            switch result {
            case .ok: lastSet = on
            case .missing: problem = .noShortcuts
            case .failed: problem = .failed
            }
        }
    }

    enum RunResult { case ok, missing, failed }

    private static func run(_ shortcut: String) async -> RunResult {
        await withCheckedContinuation { cont in
            DispatchQueue.global(qos: .userInitiated).async {
                func shortcuts(_ args: [String]) -> (Int32, String) {
                    let p = Process()
                    p.executableURL = URL(fileURLWithPath: "/usr/bin/shortcuts")
                    p.arguments = args
                    let pipe = Pipe()
                    p.standardOutput = pipe
                    p.standardError = FileHandle.nullDevice
                    guard (try? p.run()) != nil else { return (-1, "") }
                    p.waitUntilExit()
                    return (p.terminationStatus, String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self))
                }
                let (_, list) = shortcuts(["list"])
                guard list.split(separator: "\n").contains(where: { $0.trimmingCharacters(in: .whitespaces).caseInsensitiveCompare(shortcut) == .orderedSame }) else {
                    return cont.resume(returning: .missing)
                }
                let (code, _) = shortcuts(["run", shortcut])
                cont.resume(returning: code == 0 ? .ok : .failed)
            }
        }
    }

    /// Open Shortcuts to make the two shortcuts.
    func openShortcuts() {
        if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.shortcuts") {
            NSWorkspace.shared.openApplication(at: url, configuration: .init())
        }
    }
}
