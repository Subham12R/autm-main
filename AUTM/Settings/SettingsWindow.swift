import AppKit
import SwiftUI

/// Settings in its own window. Autm is an accessory app with no main window, so this is opened
/// from the status-bar menu instead of the SwiftUI Settings scene.
final class SettingsWindow: NSObject, NSWindowDelegate {
    private let model: SettingsModel
    private let voice: VoiceSettings
    private var window: NSWindow?

    init(model: SettingsModel, voice: VoiceSettings) {
        self.model = model
        self.voice = voice
    }

    func show() {
        if window == nil {
            let host = NSHostingController(rootView: SettingsView(model: model, voice: voice))
            let w = NSWindow(contentViewController: host)
            w.title = "Autm Settings"
            w.styleMask = [.titled, .closable, .miniaturizable]
            w.setContentSize(NSSize(width: 560, height: 460))
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.center()
            window = w
        }
        model.refresh()
        NSApp.activate()
        window?.makeKeyAndOrderFront(nil)
    }
}
