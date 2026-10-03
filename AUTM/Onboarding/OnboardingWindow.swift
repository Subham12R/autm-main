import AppKit
import SwiftUI

/// Hosts `OnboardingView` in a borderless-looking window, centered on the notch screen.
final class OnboardingWindow: NSObject, NSWindowDelegate {
    private let center: PermissionCenter
    private let voice: VoiceSettings
    private var window: NSWindow?
    private var onFinish: (() -> Void)?

    init(center: PermissionCenter, voice: VoiceSettings) {
        self.center = center
        self.voice = voice
    }

    /// `onFinish` runs once when the window closes (Done, Later, or the close button).
    func show(onFinish: (() -> Void)? = nil) {
        self.onFinish = onFinish
        if window == nil {
            let view = OnboardingView(center: center, voice: voice,
                                      onDone: { [weak self] in self?.close() },
                                      onRelaunch: { Self.relaunch() })
            let w = NSWindow(contentRect: .zero,
                             styleMask: [.titled, .closable, .fullSizeContentView],
                             backing: .buffered, defer: false)
            let host = NSHostingController(rootView: view)
            w.contentViewController = host
            w.setContentSize(host.view.fittingSize)     // size first so centering below is right
            w.titleVisibility = .hidden
            w.titlebarAppearsTransparent = true
            w.isMovableByWindowBackground = true
            w.backgroundColor = .black
            w.isReleasedWhenClosed = false
            w.delegate = self
            window = w
        }
        guard let window else { return }
        let screen = NSScreen.screens.first { $0.safeAreaInsets.top > 0 } ?? NSScreen.main
        if let frame = screen?.visibleFrame {
            let size = window.frame.size
            window.setFrameOrigin(NSPoint(x: frame.midX - size.width / 2, y: frame.midY - size.height / 2 + 60))
        }
        // a background (accessory) app may be refused activation; order front regardless,
        // without making it float over System Settings once the user clicks Allow
        window.orderFrontRegardless()
        window.makeKey()
        NSApp.activate()
    }

    func close() {
        window?.close()
    }

    func windowWillClose(_ notification: Notification) {
        let finish = onFinish
        onFinish = nil
        finish?()
    }

    /// Start a fresh copy after a moment, then quit this one.
    private static func relaunch() {
        let path = Bundle.main.bundlePath
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", "sleep 0.6; /usr/bin/open -n \"$0\"", path]
        try? p.run()
        NSApp.terminate(nil)
    }
}
