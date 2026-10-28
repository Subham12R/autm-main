import AppKit
import ApplicationServices
import Observation

/// Whether the app in front is full screen (a video, Keynote, a game, a full-screen editor). Autm's notch and
/// the idle dictation indicator stay out of full-screen spaces; they step in only while you're using them
/// (talking, a running task, an approval, dictating) and step back out after. The basket and Autm's cursor
/// only ever appear because you or a task asked for them, so they keep showing there.
///
/// Read from the front app's focused window (`AXFullScreen`) whenever the space or the front app changes.
@Observable
final class FullScreen {
    static let shared = FullScreen()

    private(set) var active = false
    @ObservationIgnored private var observers: [NSObjectProtocol] = []

    func start() {
        guard observers.isEmpty else { return }
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.activeSpaceDidChangeNotification, NSWorkspace.didActivateApplicationNotification] {
            observers.append(center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.refresh() }
            })
        }
        refresh()
    }

    func refresh() {
        let now = Self.frontIsFullScreen()
        if now != active { active = now }
        // the window animates into its own space: look again once it has arrived
        Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(700))
            let later = Self.frontIsFullScreen()
            if let self, later != self.active { self.active = later }
        }
    }

    private static func frontIsFullScreen() -> Bool {
        guard let app = NSWorkspace.shared.frontmostApplication,
              app.processIdentifier != ProcessInfo.processInfo.processIdentifier else { return false }
        let ax = AXUIElementCreateApplication(app.processIdentifier)
        var window: CFTypeRef?
        guard AXUIElementCopyAttributeValue(ax, kAXFocusedWindowAttribute as CFString, &window) == .success,
              let window, CFGetTypeID(window) == AXUIElementGetTypeID() else { return false }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(window as! AXUIElement, "AXFullScreen" as CFString, &value) == .success else { return false }
        return (value as? Bool) ?? false
    }

    /// The collection behavior for an overlay panel: on every space, and in full-screen ones only while `needed`.
    static func behavior(_ base: NSWindow.CollectionBehavior, needed: Bool) -> NSWindow.CollectionBehavior {
        needed ? base.union(.fullScreenAuxiliary) : base.subtracting(.fullScreenAuxiliary)
    }
}
