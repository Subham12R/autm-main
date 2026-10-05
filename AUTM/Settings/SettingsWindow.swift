import AppKit
import SwiftUI

/// Settings in its own window. Autm is an accessory app with no main window, so this is opened
/// from the status-bar menu instead of the SwiftUI Settings scene.
final class SettingsWindow: NSObject, NSWindowDelegate {
    private let model: SettingsModel
    private let voice: VoiceSettings
    private let hub: HubSettings
    private var window: NSWindow?

    init(model: SettingsModel, voice: VoiceSettings, hub: HubSettings) {
        self.model = model
        self.voice = voice
        self.hub = hub
    }

    func show() {
        if window == nil {
            let host = NSHostingController(rootView: SettingsView(model: model, voice: voice, hub: hub))
            host.sizingOptions = []                         // the window sets the size, not the content
            let w = NSWindow(contentViewController: host)
            w.title = "Autm Settings"
            w.styleMask = [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView]
            w.titlebarAppearsTransparent = true             // glass all the way up, under the traffic lights
            w.titleVisibility = .hidden
            w.isMovableByWindowBackground = true
            w.isOpaque = false
            w.backgroundColor = .clear
            w.appearance = NSAppearance(named: .darkAqua)
            w.setContentSize(NSSize(width: 820, height: 640))
            w.contentMinSize = NSSize(width: 780, height: 600)
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.center()
            window = w
        }
        model.refresh()
        NSApp.activate()
        window?.makeKeyAndOrderFront(nil)
    }

    // the dictation indicator's preview shows only while Settings is in front
    func windowDidBecomeKey(_ notification: Notification) { DictationSettings.shared.settingsFront = true }
    func windowDidResignKey(_ notification: Notification) { DictationSettings.shared.settingsFront = false }
    func windowWillClose(_ notification: Notification) { DictationSettings.shared.settingsFront = false }
}
