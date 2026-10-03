import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private let notch = NotchController()
    private let permissions = PermissionCenter()
    private let voiceSettings = VoiceSettings()
    private lazy var bridge = BackendBridge(feed: notch.feed, state: notch.state, permissions: permissions)
    private lazy var onboarding = OnboardingWindow(center: permissions, voice: voiceSettings)
    private lazy var voice = VoiceController(state: notch.state, permissions: permissions, settings: voiceSettings,
                                             feed: notch.feed,
                                             send: { [bridge] in bridge.send($0) })
    private let settingsModel = SettingsModel()
    private lazy var settingsWindow = SettingsWindow(model: settingsModel, voice: voiceSettings)
    private var statusMenu: StatusMenu?
    private var devBoard: NSWindow?

    /// The Swift demo drives the notch without Python (debug builds only).
    private static var uiOnlyDemo: Bool {
        #if DEBUG
        DemoTimeline.isEnabled
        #else
        false
        #endif
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        notch.start()
        permissions.startPolling()
        ScreenCapture.clearAll()           // stale captures from a previous run

        let uiOnly = Self.uiOnlyDemo
        if uiOnly {
            notch.state.backendConnected = true
        } else {
            bridge.start()
        }
        settingsModel.send = { [bridge] in bridge.send($0) }
        bridge.onSettingsInfo = { [settingsModel] in settingsModel.received($0) }
        let menu = StatusMenu(state: notch.state, voice: voiceSettings)
        menu.onStop = { [bridge] all in bridge.stopTask(all: all) }
        menu.onSettings = { [settingsWindow] in settingsWindow.show() }
        menu.onOpenData = { [settingsModel] in settingsModel.openDataFolder() }
        menu.onQuit = { NSApp.terminate(nil) }          // applicationWillTerminate stops the backend
        statusMenu = menu

        // first run, or something required was revoked; -AUTMOnboarding YES forces it.
        // The notch stays hidden until onboarding is closed, then animates in.
        let goLive = { [weak self] in
            guard let self else { return }
            notch.reveal()
            if !uiOnly { voice.start() }      // ⌥Space only once the notch is live
            bridge.onPrompt = { [weak self] in self?.voice.listenForReply() }
            bridge.onPromptClosed = { [weak self] in self?.voice.stopReplyListening() }
            voice.onStop = { [weak self] all in self?.bridge.stopTask(all: all) }
        }
        #if DEBUG
        let skipOnboarding = UserDefaults.standard.bool(forKey: "AUTMSkipOnboarding")   // dev: go straight to the notch
        #else
        let skipOnboarding = false
        #endif
        let needsOnboarding = !permissions.allRequiredGranted && !uiOnly && !skipOnboarding
        if needsOnboarding || UserDefaults.standard.bool(forKey: "AUTMOnboarding") {
            onboarding.show(onFinish: goLive)
        } else {
            goLive()
        }

        #if DEBUG
        let defaults = UserDefaults.standard
        // -AUTMTask "<text>" (or "a || b || c"): send typed tasks once the backend is up, each after
        // the previous one finished (agent end-to-end tests)
        if let text = defaults.string(forKey: "AUTMTask") {
            Task { [notch, bridge] in
                while !notch.state.backendConnected { try? await Task.sleep(for: .milliseconds(200)) }
                try? await Task.sleep(for: .seconds(1.5))
                for task in text.components(separatedBy: "||").map({ $0.trimmingCharacters(in: .whitespaces) })
                where !task.isEmpty {
                    bridge.send(.userTask(UserTask(text: task, source: .voice)))
                    try? await Task.sleep(for: .seconds(1))
                    while notch.state.isWorking { try? await Task.sleep(for: .milliseconds(200)) }
                    try? await Task.sleep(for: .seconds(2))
                }
            }
        }
        // -AUTMVoiceFile <path>: push-to-talk from an audio file; -AUTMWakeFile <path>: same for the wake word
        if let path = defaults.string(forKey: "AUTMVoiceFile") ?? defaults.string(forKey: "AUTMWakeFile") {
            let wakeTest = defaults.string(forKey: "AUTMWakeFile") != nil
            Task { [notch, voice] in
                while !notch.state.backendConnected { try? await Task.sleep(for: .milliseconds(200)) }
                try? await Task.sleep(for: .seconds(1))
                let url = URL(fileURLWithPath: path)
                if wakeTest { await voice.simulateWake(file: url) } else { await voice.simulate(file: url) }
            }
        }
        #endif

        #if DEBUG
        // -AUTMOpenSettings YES: open Settings at launch (UI checks)
        if UserDefaults.standard.bool(forKey: "AUTMOpenSettings") {
            Task { [notch, settingsWindow] in
                while !notch.state.backendConnected { try? await Task.sleep(for: .milliseconds(200)) }
                settingsWindow.show()
            }
        }
        // -AUTMDuckTest YES: dim and restore the output volume once, log the levels, quit
        if UserDefaults.standard.bool(forKey: "AUTMDuckTest") {
            Task {
                await AudioDucker().selfTest()
                NSApp.terminate(nil)
            }
        }
        // -AUTMSettingsSnapshot <dir>: render every Settings page to PNGs (no screen capture), then quit
        if let dir = UserDefaults.standard.string(forKey: "AUTMSettingsSnapshot") {
            Task { [notch, settingsModel, voiceSettings] in
                while !notch.state.backendConnected { try? await Task.sleep(for: .milliseconds(200)) }
                settingsModel.refresh()
                while settingsModel.info == nil { try? await Task.sleep(for: .milliseconds(100)) }
                SettingsSnapshot.render(model: settingsModel, voice: voiceSettings, to: URL(fileURLWithPath: dir))
                NSApp.terminate(nil)
            }
        }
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
        voice.shutdown()
        bridge.stop()
    }
}
