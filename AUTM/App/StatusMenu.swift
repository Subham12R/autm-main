import AppKit
import Observation

/// Menu-bar item (spec M8): what Autm is doing, stop, pause listening, settings, quit.
/// The icon is a tiny mascot: plain while idle, tinted while working or learning, faded when paused.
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

    /// The mascot itself: its soft pebble body (the white agent's radii, smoothed like BlobView)
    /// with the two slanted pill eyes cut out. Template (adapts to the menu bar) unless tinted;
    /// eyes shut to slits while paused.
    private static func mascot(tint: NSColor?, sleepy: Bool = false) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let image = NSImage(size: size, flipped: false) { _ in
            let c = CGPoint(x: 9, y: 9)
            (tint ?? .black).setFill()
            pebble(center: c, radius: 7.9).fill()
            NSGraphicsContext.current?.compositingOperation = .destinationOut
            for dx in [-2.7, 2.5] {
                let t = NSAffineTransform()
                t.translateX(by: c.x + dx, yBy: c.y + 0.4)
                t.rotate(byDegrees: -10)
                let w = 2.0, h = sleepy ? 1.1 : 5.0
                let eye = NSBezierPath(roundedRect: NSRect(x: -w / 2, y: -h / 2, width: w, height: h),
                                       xRadius: w / 2, yRadius: min(w, h) / 2)
                eye.transform(using: t as AffineTransform)
                eye.fill()
            }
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
