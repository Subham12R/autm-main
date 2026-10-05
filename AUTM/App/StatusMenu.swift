import AppKit
import Observation

/// Menu-bar item (spec M8): what Autm is doing, stop, pause listening, settings, quit.
/// The icon is the mascot's bust: plain while idle, tinted while working or learning, faded when paused.
final class StatusMenu: NSObject, NSMenuDelegate {
    private let state: NotchState
    private let voice: VoiceSettings
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    var onStop: ((Bool) -> Void)?
    var onSettings: (() -> Void)?
    var onOpenData: (() -> Void)?
    var onQuit: (() -> Void)?

    init(state: NotchState, voice: VoiceSettings) {
        self.state = state
        self.voice = voice
        super.init()
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        item.button?.setAccessibilityLabel("Autm")
        track()
    }

    // MARK: icon

    private enum Look { case idle, working, learning, paused }

    private var look: Look {
        if !state.backendConnected || voice.paused { return .paused }
        if state.learning { return .learning }
        return state.isWorking ? .working : .idle
    }

    /// Re-render whenever something the icon depends on changes.
    private func track() {
        withObservationTracking { [weak self] in
            guard let self else { return }
            render(look)
        } onChange: { [weak self] in
            let menu = self                 // a let, so the hop to the main actor captures no var
            Task { @MainActor in menu?.track() }
        }
    }

    private func render(_ look: Look) {
        let tint: NSColor? = switch look {
            case .idle, .paused: nil
            case .working: .systemGreen
            case .learning: .systemRed
        }
        item.button?.image = Self.mascot(tint: tint, sleepy: look == .paused)
        item.button?.alphaValue = look == .paused ? 0.45 : 1
        item.button?.toolTip = switch look {
            case .idle: "Autm"
            case .working: "Autm is working"
            case .learning: "Autm is learning"
            case .paused: state.backendConnected ? "Autm: listening paused" : "Autm is starting…"
        }
    }

    /// The mascot's bust: notch-shaped head with a hollow screen, two eyes and a smile.
    /// Template (adapts to the menu bar) unless tinted; eyes shut to slits while paused.
    private static func mascot(tint: NSColor?, sleepy: Bool = false) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let image = NSImage(size: size, flipped: false) { _ in
            (tint ?? .black).setFill()
            NSBezierPath(ovalIn: NSRect(x: 5, y: -4, width: 8, height: 8.5)).fill()                    // shoulders
            NSBezierPath(roundedRect: NSRect(x: 1, y: 3.8, width: 16, height: 12), xRadius: 5, yRadius: 5).fill()
            NSGraphicsContext.current?.compositingOperation = .destinationOut
            NSBezierPath(roundedRect: NSRect(x: 2.8, y: 5.6, width: 12.4, height: 8.4), xRadius: 3.6, yRadius: 3.6).fill()
            NSGraphicsContext.current?.compositingOperation = .sourceOver
            let eyeH: CGFloat = sleepy ? 1 : 3.4
            for x in [5.9, 10.1] {
                NSBezierPath(roundedRect: NSRect(x: x, y: 10.9 - eyeH / 2, width: 2, height: eyeH),
                             xRadius: 1, yRadius: min(1, eyeH / 2)).fill()
            }
            NSBezierPath(roundedRect: NSRect(x: 7.6, y: 7.1, width: 2.8, height: 1.3), xRadius: 0.65, yRadius: 0.65).fill()
            return true
        }
        image.isTemplate = tint == nil
        return image
    }

    // MARK: menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let status = NSMenuItem(title: statusLine, action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        if !state.queued.isEmpty {
            let q = NSMenuItem(title: "\(state.queued.count) waiting", action: nil, keyEquivalent: "")
            q.isEnabled = false
            menu.addItem(q)
        }
        menu.addItem(.separator())

        let stop = add(menu, "Stop Task", #selector(stopTask), key: "\u{1b}", mods: [.option])
        stop.isEnabled = state.isWorking
        let stopAll = add(menu, "Stop Everything", #selector(stopAll), key: "\u{1b}", mods: [.option, .shift])
        stopAll.isEnabled = state.isWorking || !state.queued.isEmpty
        add(menu, voice.paused ? "Resume Listening" : "Pause Listening", #selector(togglePause))
        menu.addItem(.separator())

        add(menu, "Settings…", #selector(openSettings), key: ",")
        add(menu, "Open Data Folder", #selector(openData))
        let build = NSMenuItem(title: "Autm \(SettingsModel.version) (\(SettingsModel.shortSHA))", action: nil, keyEquivalent: "")
        build.isEnabled = false
        menu.addItem(build)
        menu.addItem(.separator())
        add(menu, "Quit Autm", #selector(quit), key: "q")
    }

    private var statusLine: String {
        if !state.backendConnected { return "Starting…" }
        if state.learning { return "Learning: show me, then say “done”" }
        if let task = state.task, state.isWorking { return "Working: \(task.label)" }
        if voice.paused { return "Listening paused" }
        return state.wakeArmed ? "Ready. Say “Hey Autm” or hold ⌥Space" : "Ready. Hold ⌥Space to talk"
    }

    @discardableResult
    private func add(_ menu: NSMenu, _ title: String, _ action: Selector, key: String = "",
                     mods: NSEvent.ModifierFlags = [.command]) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.keyEquivalentModifierMask = mods
        item.target = self
        menu.addItem(item)
        return item
    }

    @objc private func stopTask() { onStop?(false) }
    @objc private func stopAll() { onStop?(true) }
    @objc private func togglePause() { voice.paused.toggle() }
    @objc private func openSettings() { onSettings?() }
    @objc private func openData() { onOpenData?() }
    @objc private func quit() { onQuit?() }
}
