import AppKit
import AVFoundation
import os

/// Voice input (spec 7.2-7.6). Push-to-talk: hold ⌥Space, speak, release. Wake word (opt-in):
/// "Hey Autm, ..." then pause. Both end in `user_task {source: voice}`.
/// States: off -> armed -> listening -> processing -> armed.
final class VoiceController {
    private let state: NotchState
    private let permissions: PermissionCenter
    private let settings: VoiceSettings
    private let feed: TaskFeed
    private let send: (Message) -> Void
    private let log = Logger(subsystem: "autm", category: "voice")

    private let wake = WakeListener()
    private let ducker = AudioDucker()
    private var suspended = false        // screen asleep or locked
    private var micHeld = false          // the teleprompter is listening
    private var observers: [NSObjectProtocol] = []
    private let hotkey = Hotkey()
    private let capture = AudioCapture()
    private let transcriber = makeTranscriber()
    /// Engines that transcribe the whole utterance (Parakeet, Whisper, cloud) get it recorded here.
    private var recorder: UtteranceRecorder?
    /// Send a recorded utterance to the backend's engine; nil if it failed (Apple's text is used then).
    var transcribe: ((URL, SpeechEngine) async -> String?)?
    private var ready = false
    private var starting: Task<Bool, Never>?
    private var limit: Task<Void, Never>?
    private var hintTask: Task<Void, Never>?
    private var pressedAt = Date()
    private var lastPartialSent = Date.distantPast
    // reply window (answering a prompt without a wake word or key)
    private var replyStart: Task<Void, Never>?
    private var replyWatch: Task<Void, Never>?
    private var replyText = ""
    private var replyChanged = Date()

    /// "Stop" / "stop everything" said to Autm: handled right here, instantly.
    var onStop: ((Bool) -> Void)?

    private static let maxUtterance: Double = 30          // spec 7.5
    private static let minPress: Double = 0.25
    private static let maxWakeWords = 30                  // longer is probably dictation, not a command
    private static let cancelPhrases = ["cancel", "never mind", "nevermind"]
    private static let stopPhrases: Set<String> = ["stop", "stop it", "stop that", "cancel that", "abort", "hold on"]
    private static let stopAllPhrases: Set<String> = ["stop everything", "cancel everything", "stop all", "cancel all"]
    // deliberate words only: "okay"/"sure" start ordinary sentences ("Okay, so…" once approved a send)
    private static let approveWords = ["approve", "approved", "yes", "yeah", "yep", "yup", "do it", "go ahead",
                                       "send it", "allow", "confirm", "proceed", "go for it"]
    private static let denyWords = ["deny", "no", "nope", "don't", "do not", "cancel", "stop", "never mind",
                                    "reject", "decline", "not now"]

    init(state: NotchState, permissions: PermissionCenter, settings: VoiceSettings, feed: TaskFeed,
         send: @escaping (Message) -> Void) {
        self.state = state
        self.permissions = permissions
        self.settings = settings
        self.feed = feed
        self.send = send
    }

    func start() {
        hotkey.onDown = { [weak self] in self?.begin() }
        hotkey.onUp = { [weak self] in self?.end() }
        HotkeySettings.shared.bind(hotkey, to: .talk)               // ⌥Space unless changed in Settings
        state.voice = .armed
        wireWake()
        settings.onChange = { [weak self] in self?.applyWake() }
        permissions.observe { [weak self] _ in self?.applyWake() }
        observeSuspension()
        Task {
            await prepare()
            applyWake()
        }
    }

    /// Download / warm the on-device model so the first press is instant.
    @discardableResult
    func prepare() async -> Bool {
        if ready { return true }
        do {
            try await transcriber.prepare()
            ready = true
            log.info("speech ready")
        } catch {
            log.error("speech unavailable: \(String(describing: error), privacy: .public)")
            FileLog.write("voice", "speech unavailable: \(error)")
        }
        return ready
    }

    // MARK: Push-to-talk

    func begin() {
        guard state.voice == .armed else { return }
        guard !settings.paused else { return showHint("Listening is paused. Resume it from the menu bar") }
        switch permissions.status(.microphone) {
        case .granted: break
        case .notDetermined:
            permissions.request(.microphone)
            return showHint("Allow the microphone, then hold ⌥Space again")
        case .denied:
            return showHint("Allow the microphone to talk to Autm")
        }
        guard ready else {
            Task { await prepare() }
            return showHint("Getting speech ready…")
        }
        if state.replyListening { endReplyNow() }   // the key takes over the reply window
        if wake.isRunning { wake.stop() }    // push-to-talk takes the mic; wake resumes after

        pressedAt = Date()
        state.transcript = ""
        state.listeningByWake = false
        state.voice = .listening
        NSSound(named: "Tink")?.play()
        dimAudio()
        sendVoiceState(.listening)
        let onText: @Sendable (String) -> Void = textSink()
        let onLevel: @Sendable (Double) -> Void = { [weak self] level in
            guard let self else { return }
            Task { @MainActor in self.state.micLevel = level }
        }
        let rec = settings.hearing.live ? nil : UtteranceRecorder()
        recorder = rec
        starting = Task { [transcriber, capture, log] in
            do {
                try await transcriber.start(onText: onText)
                try capture.start(sink: { transcriber.append($0); rec?.append($0) }, level: onLevel)
                return true
            } catch {
                log.error("couldn't start listening: \(String(describing: error), privacy: .public)")
                FileLog.write("voice", "couldn't start listening: \(error)")
                return false
            }
        }
        limit = Task { [weak self] in
            try? await Task.sleep(for: .seconds(Self.maxUtterance))
            guard !Task.isCancelled else { return }
            self?.end()
        }
    }

    func end() {
        guard state.voice == .listening else { return }
        limit?.cancel()
        let tooShort = Date().timeIntervalSince(pressedAt) < Self.minPress
        state.voice = .processing
        ducker.restore()                         // back up while the last words are transcribed
        state.micLevel = 0
        sendVoiceState(.processing)
        Task {
            let started = await starting?.value ?? false
            try? await Task.sleep(for: .milliseconds(250))   // people let go on the last syllable
            capture.stop()
            var text = started ? await transcriber.finish() : ""
            if let rec = recorder, let url = rec.finish(), started, !tooShort, let transcribe {
                // your engine's text replaces Apple's live preview (kept if the engine fails)
                if let better = await transcribe(url, settings.hearing), !better.isEmpty {
                    FileLog.write("voice", "\(settings.hearing.rawValue): \(better) (apple heard: \(text))")
                    text = better
                }
            }
            recorder = nil
            complete(text, tooShort: tooShort)
        }
    }

    /// Transcript callback (any thread) -> `partial` on the main actor.
    private func textSink() -> @Sendable (String) -> Void {
        { [weak self] text in
            guard let self else { return }
            Task { @MainActor in self.partial(text) }
        }
    }

    private func partial(_ text: String) {
        guard state.voice == .listening else { return }
        state.transcript = DictionaryStore.shared.correct(text)
        if Date().timeIntervalSince(lastPartialSent) > 0.3 {   // throttle what Python sees
            lastPartialSent = Date()
            sendVoiceState(.listening, partial: state.transcript)
        }
    }

    private func complete(_ raw: String, tooShort: Bool) {
        ducker.restoreNow()                      // before the request runs: "volume up" starts from your level
        let text = DictionaryStore.shared.correct(raw.trimmingCharacters(in: .whitespacesAndNewlines))   // your corrections
        let normalized = text.lowercased().trimmingCharacters(in: .punctuationCharacters)
        let byWake = state.listeningByWake
        if let confirm = state.pendingConfirm, !text.isEmpty, let verdict = Self.approval(in: text) {
            confirm.resolve(verdict)                       // spoken answer to an approval
        } else if let ask = state.pendingAsk, !text.isEmpty, !tooShort {
            ask.resolve(text, .voice)                      // spoken answer to a question
        } else if Self.stopAllPhrases.contains(normalized) || Self.stopPhrases.contains(normalized) {
            log.info("voice stop")
            onStop?(Self.stopAllPhrases.contains(normalized))
        } else if byWake && text.split(separator: " ").count > Self.maxWakeWords {
            log.info("wake command too long (\(text.split(separator: " ").count) words); ignored as dictation")
            FileLog.write("voice", "wake command too long, ignored: \(text)")
            showHint("That was long, so I left it. Try a short command")
        } else if tooShort || text.isEmpty || Self.cancelPhrases.contains(normalized) {
            log.info("voice cancelled")
            FileLog.write("voice", "cancelled")
        } else if let snippet = SnippetStore.shared.spoken(text) {    // "insert my address": typed right here
            FileLog.write("voice", "snippet: \(snippet.trigger)")
            do { try Actions.insert(snippet.text) } catch { showHint("Allow Accessibility for Autm to type snippets") }
        } else {
            log.info("voice -> user_task: \(text, privacy: .public)")
            FileLog.write("voice", "heard: \(text)")
            send(.userTask(UserTask(text: text, source: .voice)))
        }
        state.transcript = ""
        state.voice = .armed
        sendVoiceState(.armed)
        applyWake()
    }

    // MARK: Reply window

    /// A prompt is showing: listen for "approve" / "deny" (or a free answer) with no wake word
    /// and no key. Ends on an answer, after 8 s of silence, or when the prompt closes.
    func listenForReply() {
        guard state.hasPrompt, state.voice == .armed, !state.replyListening, ready,
              permissions.status(.microphone) == .granted else { return }
        if wake.isRunning { wake.stop() }
        state.replyListening = true
        dimAudio()
        replyText = ""
        replyChanged = Date()
        let onText: @Sendable (String) -> Void = textSinkForReply()
        let onLevel: @Sendable (Double) -> Void = { [weak self] level in
            guard let self else { return }
            Task { @MainActor in if self.state.replyListening { self.state.micLevel = level } }
        }
        replyStart = Task { [transcriber, capture, log] in
            do {
                try await transcriber.start(onText: onText)
                try capture.start(sink: { transcriber.append($0) }, level: onLevel)
            } catch {
                log.error("reply window failed: \(String(describing: error), privacy: .public)")
            }
        }
        let opened = Date()
        replyWatch = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(200))
                guard let self, self.state.replyListening else { return }
                self.settleReply()
                guard self.state.replyListening else { return }
                let quiet = Date().timeIntervalSince(self.replyChanged)
                if self.state.pendingAsk != nil, !self.replyText.isEmpty, quiet > 1.2 {
                    let answer = self.replyText
                    self.stopReplyListening()
                    self.state.pendingAsk?.resolve(answer, .voice)
                    return
                }
                if (self.replyText.isEmpty && Date().timeIntervalSince(opened) > 8) || Date().timeIntervalSince(opened) > 20 {
                    self.stopReplyListening()           // the prompt stays; click or ⌥Space still work
                    return
                }
            }
        }
    }

    func stopReplyListening() {
        guard state.replyListening else { return }
        state.replyListening = false
        state.micLevel = 0
        ducker.restore()
        replyWatch?.cancel()
        let started = replyStart
        Task { [capture, transcriber] in
            await started?.value
            capture.stop()
            transcriber.cancel()
            applyWake()
        }
    }

    /// Synchronous teardown when push-to-talk needs the mic right now.
    private func endReplyNow() {
        state.replyListening = false
        ducker.restoreNow()
        replyWatch?.cancel()
        capture.stop()
        transcriber.cancel()
    }

    private func textSinkForReply() -> @Sendable (String) -> Void {
        { [weak self] text in
            guard let self else { return }
            Task { @MainActor in self.heardReply(text) }
        }
    }

    private func heardReply(_ text: String) {
        guard state.replyListening else { return }
        if text != replyText {
            replyText = text
            replyChanged = Date()
        }
        // "no" acts at once (declining is always safe); "yes" waits until you've stopped talking,
        // so the first word of a longer sentence can never approve anything
        if state.pendingConfirm != nil, Self.approval(in: text) == false {
            log.info("spoken approval: deny")
            stopReplyListening()
            state.pendingConfirm?.resolve(false)
        }
    }

    /// Called by the reply watcher once speech has paused.
    private func settleReply() {
        guard state.replyListening, let confirm = state.pendingConfirm,
              Date().timeIntervalSince(replyChanged) > 0.8, let verdict = Self.approval(in: replyText) else { return }
        log.info("spoken approval: \(verdict ? "approve" : "deny", privacy: .public)")
        FileLog.write("voice", "spoken approval: \(verdict ? "approve" : "deny")")
        stopReplyListening()
        confirm.resolve(verdict)
    }

    // MARK: Ducking

    private func dimAudio() {
        if settings.duckAudio { ducker.duck() }
    }

    /// App is quitting: never leave the volume dimmed.
    func shutdown() {
        ducker.restoreNow()
    }

    /// true = approve, false = deny, nil = neither. The phrase said first wins ("no, do it" = deny).
    static func approval(in text: String) -> Bool? {
        // an answer is short and starts with the answer: "yes", "no, don't", "yes send it"
        let words = text.split(whereSeparator: { !$0.isLetter && $0 != "'" })
        guard !words.isEmpty, words.count <= 5 else { return nil }
        let lead = " " + words.prefix(2).joined(separator: " ").lowercased() + " "
        guard (approveWords + denyWords).contains(where: { lead.contains(" \($0.split(separator: " ")[0]) ") }) else { return nil }
        let t = " " + text.lowercased().components(separatedBy: CharacterSet.letters.union(.whitespaces).union(CharacterSet(charactersIn: "'")).inverted).joined() + " "
        func firstIndex(_ words: [String]) -> String.Index? {
            words.compactMap { t.range(of: " \($0) ")?.lowerBound }.min()
        }
        switch (firstIndex(approveWords), firstIndex(denyWords)) {
        case let (a?, d?): return a < d
        case (_?, nil): return true
        case (nil, _?): return false
        default: return nil
        }
    }

    // MARK: Wake word

    private func wireWake() {
        wake.onTrigger = { [weak self] in
            guard let self, state.voice == .armed else { return }
            state.transcript = ""
            state.listeningByWake = true
            state.voice = .listening
            NSSound(named: "Tink")?.play()
            dimAudio()
            sendVoiceState(.listening)
        }
        wake.onCommandText = { [weak self] text in self?.partial(text) }
        wake.onLevel = { [weak self] level in self?.state.micLevel = level }
        wake.onCommand = { [weak self] text in
            guard let self, state.voice == .listening else { return }
            state.voice = .processing
            state.micLevel = 0
            sendVoiceState(.processing)
            complete(text, tooShort: false)
        }
    }

    /// Run the wake listener only when it's wanted and possible: opted in, mic allowed,
    /// screen awake and unlocked, and not mid-utterance.
    private func applyWake() {
        let wanted = settings.wakeWordEnabled && !settings.paused && !suspended && !micHeld
            && permissions.status(.microphone) == .granted && ready
        if wanted, state.voice == .armed, !wake.isRunning {
            wake.start()
            log.info("wake word armed")
        } else if !wanted, wake.isRunning {
            wake.stop()
            log.info("wake word off")
        }
        state.wakeArmed = wanted
    }

    /// The teleprompter follows your voice: the wake word lets go of the mic meanwhile (push-to-talk
    /// still works and takes it back for a moment).
    func holdMic(_ held: Bool) {
        micHeld = held
        applyWake()
    }

    /// Disarm while the screen sleeps or is locked (spec 7.4).
    private func observeSuspension() {
        let ws = NSWorkspace.shared.notificationCenter
        let dn = DistributedNotificationCenter.default()
        let pairs: [(NotificationCenter, Notification.Name, Bool)] = [
            (ws, NSWorkspace.screensDidSleepNotification, true),
            (ws, NSWorkspace.screensDidWakeNotification, false),
            (dn, Notification.Name("com.apple.screenIsLocked"), true),
            (dn, Notification.Name("com.apple.screenIsUnlocked"), false),
        ]
        for (center, name, suspend) in pairs {
            observers.append(center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated {
                    self?.suspended = suspend
                    self?.applyWake()
                }
            })
        }
    }

    private func sendVoiceState(_ s: VoiceState, partial: String? = nil) {
        send(.voiceState(VoiceStatus(state: s, partial: partial)))
    }

    private func showHint(_ text: String) {
        hintTask?.cancel()
        state.hint = text
        feed.peek(2.5)
        hintTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(3))
            guard !Task.isCancelled else { return }
            self?.state.hint = nil
        }
    }

    // MARK: Test hook

    #if DEBUG
    /// Stream an audio file through the real pipeline at real-time pace (no mic, no hotkey).
    func simulate(file url: URL) async {
        guard await prepare(), let file = try? AVAudioFile(forReading: url) else {
            log.error("simulate: can't read \(url.path, privacy: .public)")
            return
        }
        pressedAt = Date()
        state.transcript = ""
        state.voice = .listening
        sendVoiceState(.listening)
        do {
            try await transcriber.start(onText: textSink())
        } catch {
            log.error("simulate: \(String(describing: error), privacy: .public)")
            state.voice = .armed
            return
        }
        let chunk = AVAudioFrameCount(file.processingFormat.sampleRate / 10)   // 100 ms
        while let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: chunk),
              (try? file.read(into: buffer, frameCount: chunk)) != nil, buffer.frameLength > 0 {
            transcriber.append(buffer)
            state.micLevel = AudioCapture.level(of: buffer)
            try? await Task.sleep(for: .milliseconds(100))
        }
        state.voice = .processing
        state.micLevel = 0
        complete(await transcriber.finish(), tooShort: false)
    }

    /// Feed an audio file to the wake listener as if it were the mic.
    func simulateWake(file url: URL) async {
        guard await prepare() else { return }
        if wake.isRunning { wake.stop() }
        await wake.feed(file: url)
        applyWake()
    }
    #endif
}
