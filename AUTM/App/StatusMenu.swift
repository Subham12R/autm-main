import AppKit
import Observation

/// Menu-bar item (spec M8): what Autm is doing, stop, pause listening, settings, quit.
/// The icon is the mascot: plain while idle, tinted while working, faded when paused.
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

    private enum Look { case idle, working, paused }

    private var look: Look {
        if !state.backendConnected || voice.paused { return .paused }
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
        }
        item.button?.image = Self.mascot(tint: tint, sleepy: look == .paused)
        item.button?.alphaValue = look == .paused ? 0.45 : 1
        item.button?.toolTip = switch look {
            case .idle: "Autm"
            case .working: "Autm is working"
            case .paused: state.backendConnected ? "Autm: listening paused" : "Autm is starting…"
        }
    }

    /// The cloud, as in the notch: a filled silhouette with its two eyes cut out (template, so it adapts to the menu
    /// bar) unless tinted; eyes shut while paused.
    private static func mascot(tint: NSColor?, sleepy: Bool = false) -> NSImage {
        let size = NSSize(width: 20, height: 18)
        let image = NSImage(size: size, flipped: true) { rect in
            let color = tint ?? .black
            let half = 9.4, cx = rect.midX, cy = rect.midY + 0.6
            func pt(_ x: Double, _ y: Double) -> NSPoint { NSPoint(x: cx + x * half, y: cy + y * half) }
            let cloud = NSBezierPath()
            for b in Cloud.puffs {
                let o = pt(b.x, b.y)
                cloud.appendOval(in: NSRect(x: o.x - b.r * half, y: o.y - b.r * half, width: 2 * b.r * half, height: 2 * b.r * half))
            }
            let body = pt(Cloud.body.x, Cloud.body.y)
            cloud.appendRoundedRect(NSRect(x: body.x, y: body.y, width: Cloud.body.w * half, height: Cloud.body.h * half),
                                    xRadius: Cloud.body.corner * half, yRadius: Cloud.body.corner * half)
            cloud.windingRule = .nonZero
            color.set()
            cloud.fill()
            guard !sleepy else { return true }                                  // eyes shut (the item is dimmed too)
            NSGraphicsContext.current?.compositingOperation = .clear       // the eyes: holes the menu bar shows through
            for e in Cloud.eyes {
                let c = pt(e.x, e.y)
                NSBezierPath(ovalIn: NSRect(x: c.x - 1.3, y: c.y - 1.7, width: 2.6, height: 3.4)).fill()
            }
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
