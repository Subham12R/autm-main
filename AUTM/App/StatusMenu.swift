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
    /// Template (adapts to the menu bar) unless tinted.
    private static func mascot(tint: NSColor?) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let image = NSImage(size: size, flipped: false) { _ in
            (tint ?? .black).setFill()
            NSBezierPath(ovalIn: NSRect(x: 4, y: -4, width: 10, height: 9)).fill()                  // shoulders
            NSBezierPath(roundedRect: NSRect(x: 1, y: 4.5, width: 16, height: 11), xRadius: 4.5, yRadius: 4.5).fill()
            NSGraphicsContext.current?.compositingOperation = .destinationOut
            NSBezierPath(roundedRect: NSRect(x: 2.8, y: 6.3, width: 12.4, height: 7.4), xRadius: 3, yRadius: 3).fill()
            NSGraphicsContext.current?.compositingOperation = .sourceOver
            for x in [5.9, 10.1] {
                NSBezierPath(roundedRect: NSRect(x: x, y: 9.4, width: 2, height: 3.2), xRadius: 1, yRadius: 1).fill()
            }
            NSBezierPath(roundedRect: NSRect(x: 7.6, y: 7.5, width: 2.8, height: 1.3), xRadius: 0.65, yRadius: 0.65).fill()
            return true
        }
        image.isTemplate = tint == nil
        return image
    }

    private static func pebble(center c: CGPoint, radius r: CGFloat) -> NSBezierPath {
        let coarse = AgentStyle.all[0].radii.map { 1 - (1 - $0) * 0.55 }
        let n = coarse.count, samples = 64
        let path = NSBezierPath()
        for i in 0..<samples {
            let u = Double(i) / Double(samples) * Double(n)
            let k = Int(u), f = u - Double(k)
            let p0 = coarse[(k - 1 + n) % n], p1 = coarse[k % n], p2 = coarse[(k + 1) % n], p3 = coarse[(k + 2) % n]
            let v = 0.5 * (2 * p1 + (p2 - p0) * f + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f * f
                           + (3 * p1 - p0 - 3 * p2 + p3) * f * f * f)
            let a = Double(i) / Double(samples) * 2 * .pi + 0.35          // a slight tilt, like the notch blob
            let pt = CGPoint(x: c.x + CGFloat(cos(a) * v) * r, y: c.y + CGFloat(sin(a) * v) * r)
            i == 0 ? path.move(to: pt) : path.line(to: pt)
        }
        path.close()
        return path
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
