import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private let notch = NotchController()
    private let permissions = PermissionCenter()
    private let voiceSettings = VoiceSettings()
    private lazy var bridge = BackendBridge(feed: notch.feed, state: notch.state, permissions: permissions)
    private lazy var onboarding = OnboardingWindow(center: permissions, voice: voiceSettings, settings: settingsModel)
    private lazy var voice = VoiceController(state: notch.state, permissions: permissions, settings: voiceSettings,
                                             feed: notch.feed,
                                             send: { [bridge] in bridge.send($0) })
    private let settingsModel = SettingsModel()
    private lazy var settingsWindow = SettingsWindow(model: settingsModel, voice: voiceSettings, hub: notch.hubSettings)
    private var statusMenu: StatusMenu?
    private lazy var speaker = Speaker(settings: voiceSettings)
    private var watchingGlow: WatchingGlow?
    private let dictationIndicator = DictationIndicator()
    private var mediaKeys: MediaKeys?
    private var shortcuts: ShortcutCenter?
    /// A question is being read out; listening for the answer starts when it's done.
    private var speakingPrompt = false
    private var devBoard: NSWindow?

    /// The Swift demo drives the notch without Python (debug builds only).
    /// Rendering snapshots (-AUTMHubSnapshot / -AUTMSettingsSnapshot): never act like a second live
    /// Autm (no hotkeys, media-key tap, notch panel or indicator) while the real one is running.
    private static var snapshotting: Bool {
        let d = UserDefaults.standard
        return ["AUTMHubSnapshot", "AUTMSettingsSnapshot", "AUTMOrbSnapshot", "AUTMBrandSnapshot", "AUTMActivitySnapshot", "AUTMUIAudit", "AUTMCursorDemo"].contains { d.string(forKey: $0) != nil }
    }

    private static var uiOnlyDemo: Bool {
        #if DEBUG
        DemoTimeline.isEnabled
        #else
        false
        #endif
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        Task { try? await BlobView.precompile() }                      // the orb's shader, before its first frame
        NSApp.setActivationPolicy(.accessory)
        #if DEBUG
        if UserDefaults.standard.bool(forKey: "AUTMNoticeTest") {   // -AUTMNoticeTest YES: check the parser, quit
            exit(NoticeSamples.run() ? 0 : 1)
        }
        #endif
        let live = !Self.snapshotting
        if live { notch.start() }
        permissions.startPolling()
        ScreenCapture.clearAll()           // stale captures from a previous run
        Task.detached(priority: .utility) { ScreenCapture.warmUpOCR() }   // eyes ready before they're needed

        let uiOnly = Self.uiOnlyDemo
        if uiOnly {
            notch.state.backendConnected = true
        } else {
            bridge.start()
        }
        settingsModel.send = { [bridge] in bridge.send($0) }
        settingsModel.request = { [bridge] in await bridge.request($0) }
        Speaker.synthesize = { [bridge] text, speed in
            let req = Synthesize(text: text, provider: ModelSettings.shared.voiceProvider(), speed: speed)
            guard case .audioClip(let a)? = await bridge.request(.synthesize(req), timeout: 30), a.error == nil,
                  !a.path.isEmpty else { return nil }
            return URL(fileURLWithPath: a.path)
        }
        voice.transcribe = { [bridge] url, engine, onScreen in
            let terms = DictionaryStore.shared.terms + onScreen.filter { !DictionaryStore.shared.terms.contains($0) }
            let req = Transcribe(path: url.path, provider: ModelSettings.shared.hearingProvider(engine),
                                 terms: terms, language: HearingChoice.language.code)
            guard case .transcript(let t)? = await bridge.request(.transcribe(req), timeout: 45) else {
                return Heard(text: "", confidence: nil, error: "no answer from the backend")
            }
            if let e = t.error { FileLog.write("voice", "\(engine.rawValue) failed: \(e)") }
            return Heard(text: t.text, confidence: t.confidence, error: t.error)
        }
        voice.polish = { [bridge] text, app in                      // dictation: "Clean up with Mind"
            let req = Polish(text: text, terms: DictionaryStore.shared.terms, app: app)
            guard case .polished(let t)? = await bridge.request(.polish(req), timeout: 15) else { return nil }
            if let e = t.error { FileLog.write("dictation", "cleanup failed: \(e)") }
            return t.text
        }
        voice.screenPolish = { [bridge] text, ctx, mind in           // dictation that knows what's on screen
            let req = Polish(text: text, terms: DictionaryStore.shared.terms, app: ctx.app, screen: ctx.text.isEmpty ? nil : ctx.text,
                             field: ctx.field, look: ctx.isThin, name: NSFullUserName(), spellOnly: !mind)
            guard case .polished(let t)? = await bridge.request(.polish(req), timeout: 60) else { return nil }
            if let e = t.error { FileLog.write("dictation", "screen cleanup: \(e)") }
            return t
        }
        // which models write and see: sent on every (re)connect and whenever Settings changes them
        bridge.onConnected = { [bridge, speaker] in
            bridge.send(.providerConfig(ModelSettings.shared.config()))
            speaker.prepareAcknowledgements()                         // "On it" ready in your voice
        }
        ModelSettings.shared.onChange = { [bridge, notch] in
            if notch.state.backendConnected { bridge.send(.providerConfig(ModelSettings.shared.config())) }
        }
        notch.hub.send = uiOnly ? nil : { [bridge] in bridge.send($0) }
        notch.hub.openSettings = { [settingsWindow] in settingsWindow.show() }
        bridge.onWidget = { [hub = notch.hub] in await hub.handle($0) }
        notch.hub.onPrompterMic = { [weak self] held in self?.voice.holdMic(held) }
        notch.hub.skills = { [settingsModel] in settingsModel.info?.skills ?? [] }
        notch.hub.refreshSkills = { [settingsModel] in settingsModel.perform(.refresh) }
        watchingGlow = WatchingGlow(state: notch.state)
        if live { dictationIndicator.start() }
        let keys = MediaKeys(state: notch.state)                    // volume / brightness in the notch
        mediaKeys = keys
        if live {
            keys.start()
            permissions.observe { _ in keys.start() }               // once Accessibility is granted
        }
        bridge.onChatReply = { [hub = notch.hub] in hub.received($0) }
        speaker.onSpeaking = { [notch] on in notch.state.speaking = on }
        bridge.onSpeak = { [speaker, notch, voiceSettings] text in
            // never over your own voice, and only if you want Autm to talk back
            guard voiceSettings.talkBack != .off, !notch.state.isVoiceActive else { return }
            speaker.say(text)
        }
        bridge.onVoiceTask = { [weak self] in
            // still working a moment later: say "On it" so you know it heard you (never over a question)
            guard let self, voiceSettings.talkBack == .everything else { return }
            let serial = bridge.taskSerial
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak self] in
                guard let self, bridge.taskSerial == serial, notch.state.isWorking, !notch.state.hasPrompt,
                      !notch.state.isVoiceActive, Date.now.timeIntervalSince(speaker.lastSpoke) > 2 else { return }
                speaker.acknowledge()
            }
        }
        bridge.onFinished = { [weak self] ok, summary in
            // "Everything": say what happened, for requests you spoke (unless the answer was just said)
            guard let self, voiceSettings.talkBack == .everything, bridge.lastTaskByVoice,
                  !notch.state.isVoiceActive, Date.now.timeIntervalSince(speaker.lastAnswer) > 3,
                  let summary, !summary.isEmpty else { return }
            speaker.say(ok ? summary : "That didn't work. \(summary)")
        }
        bridge.onPromptText = { [weak self] text in
            guard let self, voiceSettings.talkBack == .everything, bridge.lastTaskByVoice else { return }
            speakingPrompt = true
            speaker.say(text) { [weak self] in          // then listen for "approve" / the answer
                guard let self, speakingPrompt else { return }
                speakingPrompt = false
                voice.listenForReply()
            }
        }
        notch.state.onListening = { [speaker] in speaker.stop() }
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
            if !uiOnly && live { voice.start() }      // ⌥Space only once the notch is live
            if !uiOnly && live {
                let center = ShortcutCenter(state: notch.state, hub: notch.hub)
                center.start()
                shortcuts = center
            }
            bridge.onPrompt = { [weak self] in
                guard let self, !speakingPrompt else { return }     // starts after the question is read
                voice.listenForReply()
            }
            bridge.onPromptClosed = { [weak self] in
                if self?.speakingPrompt == true { self?.speakingPrompt = false; self?.speaker.stop() }
                self?.voice.stopReplyListening()
            }
            voice.onStop = { [weak self] all in self?.bridge.stopTask(all: all) }
        }
        #if DEBUG
        let skipOnboarding = UserDefaults.standard.bool(forKey: "AUTMSkipOnboarding")   // dev: go straight to the notch
        #else
        let skipOnboarding = false
        #endif
        let needsOnboarding = (!permissions.allRequiredGranted || !OnboardingWindow.seenCurrent) && !uiOnly && !skipOnboarding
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
                let hubSettings = notch.hubSettings
                while !notch.state.backendConnected { try? await Task.sleep(for: .milliseconds(200)) }
                settingsModel.refresh()
                while settingsModel.info == nil { try? await Task.sleep(for: .milliseconds(100)) }
                SettingsSnapshot.render(model: settingsModel, voice: voiceSettings, hub: hubSettings, to: URL(fileURLWithPath: dir))
                NSApp.terminate(nil)
            }
        }
        // -AUTMCursorDemo YES: Autm's cursor glides to four points, clicks and types, then quits (live check)
        if UserDefaults.standard.bool(forKey: "AUTMCursorDemo") {
            Task { @MainActor in
                let f = NSScreen.main?.frame ?? .zero
                let points = [CGPoint(x: f.width * 0.3, y: f.height * 0.35), CGPoint(x: f.width * 0.6, y: f.height * 0.4),
                              CGPoint(x: f.width * 0.55, y: f.height * 0.65), CGPoint(x: f.width * 0.35, y: f.height * 0.6)]
                for (i, p) in points.enumerated() {
                    await AgentCursor.shared.show(at: p, i == 2 ? .type : .click)
                    FileLog.write("cursor", "at \(Int(p.x)),\(Int(p.y))")
                    try? await Task.sleep(for: .milliseconds(700))
                }
                NSApp.terminate(nil)
            }
        }
        // -AUTMScreenDemo "<what to say>" -AUTMScreenDelay <s>: after the delay (focus an app), dictate that text into it
        if let said = UserDefaults.standard.string(forKey: "AUTMScreenDemo") {
            Task { @MainActor [voice] in
                let delay = UserDefaults.standard.double(forKey: "AUTMScreenDelay")
                try? await Task.sleep(for: .seconds(max(delay, 5)))
                if let id = UserDefaults.standard.string(forKey: "AUTMScreenApp") {     // bring that app forward first
                    NSRunningApplication.runningApplications(withBundleIdentifier: id).first?.activate()
                    try? await Task.sleep(for: .seconds(2))
                }
                if let c = await Task.detached(operation: { ScreenContext.read() }).value {
                    FileLog.write("screendemo", "app=\(c.app ?? "?") window=\(c.window ?? "?") field=\(c.field ?? "-") text=\(c.fieldIsText) chars=\(c.text.count) thin=\(c.isThin)")
                    FileLog.write("screendemo", "screen: \(c.text.prefix(200)) … \(c.text.suffix(300))".replacingOccurrences(of: "\n", with: " | "))
                }
                await voice.debugDictate(said)
                try? await Task.sleep(for: .seconds(3))
                NSApp.terminate(nil)
            }
        }
        // -AUTMUIAudit <dir>: render every notch state to PNGs for scripts/ui_audit.py, then quit
        if let dir = UserDefaults.standard.string(forKey: "AUTMUIAudit") {
            Task { await UIAudit.run(to: URL(fileURLWithPath: dir)) }
        }
        // -AUTMHubTab <tab>: open the notch pinned on a widget tab (UI checks)
        if let tab = UserDefaults.standard.string(forKey: "AUTMHubTab").flatMap(WidgetID.init(rawValue:)) {
            Task { [notch] in
                while !notch.state.revealed { try? await Task.sleep(for: .milliseconds(100)) }
                notch.state.tab = tab
                notch.hub.activate(tab)
                notch.state.hubPinned = true
            }
        }
        // -AUTMHubSnapshot <dir>: render every notch hub tab to PNGs, then quit
        if let dir = UserDefaults.standard.string(forKey: "AUTMOrbSnapshot") {
            Task {
                await HubSnapshot.renderOrbs(to: URL(fileURLWithPath: dir))
                NSApp.terminate(nil)
            }
        }
        if let dir = UserDefaults.standard.string(forKey: "AUTMActivitySnapshot") {
            Task { await HubSnapshot.renderActivities(to: URL(fileURLWithPath: dir)) }
        }
        if let dir = UserDefaults.standard.string(forKey: "AUTMBrandSnapshot") {
            Task {
                await HubSnapshot.renderBrand(to: URL(fileURLWithPath: dir))
                NSApp.terminate(nil)
            }
        }
        if let dir = UserDefaults.standard.string(forKey: "AUTMHubSnapshot") {
            Task { await HubSnapshot.render(to: URL(fileURLWithPath: dir)) }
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
