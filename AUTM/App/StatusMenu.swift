import AppKit
import Observation

/// Menu-bar item (spec M8): what Autm is doing, stop, pause listening, settings, quit.
/// The icon is the orb: plain while idle, tinted while working or learning, faded when paused.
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

    /// The orb: a ring with a soft core and a highlight, like the agent in the notch. Template (adapts to
    /// the menu bar) unless tinted; dimmed to a thin ring while paused.
    private static func mascot(tint: NSColor?, sleepy: Bool = false) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let image = NSImage(size: size, flipped: false) { _ in
            let color = tint ?? .black
            color.setStroke()
            let ring = NSBezierPath(ovalIn: NSRect(x: 2.2, y: 2.2, width: 13.6, height: 13.6))
            ring.lineWidth = sleepy ? 1.2 : 1.7
            ring.stroke()
            guard !sleepy else { return true }
            color.withAlphaComponent(0.55).setFill()
            NSBezierPath(ovalIn: NSRect(x: 5.2, y: 5.2, width: 7.6, height: 7.6)).fill()     // the core
            color.setFill()
            NSBezierPath(ovalIn: NSRect(x: 5.6, y: 9.4, width: 3.2, height: 3.2)).fill()     // the highlight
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
        add(menu, ScreenRecorder.shared.isActive ? "Stop Recording" : "Record Screen", #selector(toggleRecording))
        add(menu, KeepAwake.shared.isOn ? "Turn Off High Alert" : "High Alert (Stay Awake)", #selector(toggleAwake))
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
    @objc private func toggleRecording() {
        ScreenRecorder.shared.isActive ? ScreenRecorder.shared.stop() : ScreenRecorder.shared.start()
    }

    @objc private func toggleAwake() { KeepAwake.shared.toggle() }

    @objc private func togglePause() { voice.paused.toggle() }
    @objc private func openSettings() { onSettings?() }
    @objc private func openData() { onOpenData?() }
    @objc private func quit() { onQuit?() }
}
