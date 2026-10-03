import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private let notch = NotchController()
    private let permissions = PermissionCenter()
    private lazy var bridge = BackendBridge(feed: notch.feed, state: notch.state, permissions: permissions)
    private lazy var onboarding = OnboardingWindow(center: permissions)
    private var devBoard: NSWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        notch.start()
        permissions.startPolling()

        #if DEBUG
        let uiOnly = DemoTimeline.isEnabled     // the Swift demo drives the notch without Python
        #else
        let uiOnly = false
        #endif
        if uiOnly {
            notch.state.backendConnected = true
        } else {
            bridge.start()
        }

        // first run, or something required was revoked; -AUTMOnboarding YES forces it.
        // The notch stays hidden until onboarding is closed, then animates in.
        if (!permissions.allRequiredGranted && !uiOnly) || UserDefaults.standard.bool(forKey: "AUTMOnboarding") {
            onboarding.show(onFinish: { [notch] in notch.reveal() })
        } else {
            notch.reveal()
        }

        #if DEBUG
        // launch with -AUTMDevBoard YES to see every mascot state in a window
        if UserDefaults.standard.bool(forKey: "AUTMDevBoard") {
            let w = NSWindow(contentViewController: NSHostingController(rootView: BlobDevBoard()))
            w.title = "Blob dev board"
            w.setContentSize(NSSize(width: 480, height: 520))
            w.center()
            w.level = .floating             // accessory apps don't come to the front on their own
            w.orderFrontRegardless()
            devBoard = w
        }
        #endif
    }

    func applicationWillTerminate(_ notification: Notification) {
        bridge.stop()
    }
}
