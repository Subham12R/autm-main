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
    private let dictateKey = Hotkey()
    /// This utterance is dictation: typed where the cursor is, never sent to Autm.
    private var dictating = false
    private var dictationApp: String?
    /// Dictation cleanup in the backend: text, the app it goes into, the selected text -> the text to type
    /// (cleaned, or the selection rewritten when `rewrite` is set). Nil when the backend didn't answer.
    var polish: ((String, String?, String?) async -> Transcript?)?
    /// Screen-aware dictation: the words, what's on screen, the selected text -> the text to paste
    /// (a spelling-fixed dictation, a reply drafted from the screen when `draft` is set, or a rewrite).
    var screenPolish: ((String, ScreenContext, String?) async -> Transcript?)?
    /// The selected text when dictation started (command mode).
    private var selectionRead: Task<String?, Never>?
    /// The screen as it was when dictation started (the field you're in, the thread you're looking at).
    private var screenRead: Task<ScreenContext?, Never>?
    private static let maxDictation: Double = 300
    private let capture = AudioCapture()
    private let transcriber = makeTranscriber()
    /// Engines that transcribe the whole utterance (Whisper, cloud) get it recorded here.
    private var recorder: UtteranceRecorder?
    /// Send a recorded utterance to the backend's engine; nil if the backend didn't answer.
    /// (recording, engine, extra terms: the names on screen while dictating) -> what it heard.
    var transcribe: ((URL, SpeechEngine, [String]) async -> Heard?)?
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
        dictateKey.onDown = { [weak self] in self?.dictateDown() }
        dictateKey.onUp = { [weak self] in self?.dictateUp() }
        HotkeySettings.shared.bind(dictateKey, to: .dictate)        // ⌃⌥Space unless changed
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
            Task { @MainActor in
                self.state.micLevel = level
                if self.dictating { DictationLive.shared.level = level }
            }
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
        let longest = dictating ? Self.maxDictation : Self.maxUtterance
        limit = Task { [weak self] in
            try? await Task.sleep(for: .seconds(longest))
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
                // your engine's text replaces Apple's live preview, unless it failed or was unsure and
                // falling back is on (Settings › Voice › Hearing)
                // dictating with the screen on: names in the thread you're answering help the engine spell them
                var onScreen: [String] = []
                if dictating, DictationSettings.shared.screenAware, let read = screenRead, let ctx = await read.value {
                    onScreen = ctx.names
                }
                let heard = await transcribe(url, settings.hearing, onScreen)
                let pick = Heard.choose(heard, apple: text, fallback: settings.fallbackToApple, floor: settings.fallbackFloor)
                FileLog.write("voice", "\(settings.hearing.rawValue) -> \(pick.used) conf=\(heard?.confidence.map { String(format: "%.2f", $0) } ?? "-") audio=\(heard?.quality ?? "-") (\(pick.text.count) chars)")
                if pick.used == "no speech" { showHint("Didn't catch that") }
                text = pick.text
            }
            recorder = nil
            if dictating { await finishDictation(text, tooShort: tooShort) } else { complete(text, tooShort: tooShort) }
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
        if dictating {                                         // dictation stays on this Mac's side
            DictationLive.shared.text = state.transcript
            return
        }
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

    // MARK: Dictation

    private func dictateDown() {
        let s = DictationSettings.shared
        guard s.enabled else { return }
        if dictating {
            if s.mode == .toggle { end() }                    // second press ends it
            return
        }
        guard state.voice == .armed else { return }
        dictating = true
        dictationApp = NSWorkspace.shared.frontmostApplication?.localizedName
        screenRead = s.screenAware
            ? Task.detached(priority: .userInitiated) { ScreenContext.read() }
            : nil
        selectionRead = s.commands ? Task.detached(priority: .userInitiated) { FocusedText.selection() } : nil
        state.dictating = true
        state.dictationInNotch = s.style == .notch
        let live = DictationLive.shared
        live.text = ""
        live.level = 0
        live.started = .now
        begin()
        if state.voice == .listening {
            live.phase = .listening
            FileLog.write("dictation", "started (\(s.mode.rawValue)) in \(dictationApp ?? "?")")
        } else {
            resetDictation()                                   // couldn't listen (permission, paused...)
        }
    }

    /// Live check (-AUTMScreenDemo): run a dictation as if `text` had been spoken, into whatever is in front.
    func debugDictate(_ text: String) async {
        dictating = true
        dictationApp = NSWorkspace.shared.frontmostApplication?.localizedName
        screenRead = Task.detached(priority: .userInitiated) { ScreenContext.read() }
        DictationLive.shared.started = .now
        await finishDictation(text, tooShort: false)
    }

    private func dictateUp() {
        if dictating && DictationSettings.shared.mode == .hold { end() }
    }

    private func finishDictation(_ raw: String, tooShort: Bool) async {
        ducker.restoreNow()
        DictationLive.shared.phase = .finishing
        let s = DictationSettings.shared
        let seconds = Date().timeIntervalSince(DictationLive.shared.started)
        let heard = DictionaryStore.shared.correct(raw.trimmingCharacters(in: .whitespacesAndNewlines))
        defer { resetDictation() }
        guard !tooShort, !heard.isEmpty else {
            FileLog.write("dictation", "nothing heard")
            return
        }
        var text = heard
        var drafted = false, rewrote = false
        var ctx: ScreenContext?
        if let read = screenRead { ctx = await read.value }
        screenRead = nil
        let selection = await selectionRead?.value ?? nil
        selectionRead = nil
        let r: Transcript?
        if let ctx, let screenPolish { r = await screenPolish(heard, ctx, selection) }
        else if let polish { r = await polish(heard, dictationApp, selection) }
        else { r = nil }
        if let r, r.rewrite == true || r.draft == true {
            guard !r.text.isEmpty else {
                showHint(r.error ?? (r.rewrite == true ? "Couldn't rewrite that" : "Couldn't draft a reply"))
                FileLog.write("dictation", "\(r.rewrite == true ? "rewrite" : "reply draft") failed: \(r.error ?? "empty")")
                return
            }
            text = r.text
            rewrote = r.rewrite == true
            drafted = !rewrote
        } else if let r, !r.text.isEmpty {
            text = r.text
        } else if s.removeFillers {
            text = Dictation.tidy(heard)                                    // the backend didn't answer
        }
        if !drafted && !rewrote { text = SnippetStore.shared.expand(text) }
        guard !text.isEmpty else { return }
        if drafted, let ctx, !(await prepareReplyField(ctx, text)) { return }
        let insert = drafted || rewrote ? DictationSettings.Insert.paste : s.insert       // a paste replaces the selection
        let ok = await Task.detached(priority: .userInitiated) {
            do {
                if insert == .paste { try await MainActor.run { try Actions.paste(text) } } else { try Actions.insert(text) }
                return true
            } catch { return false }
        }.value
        if !ok { showHint("Allow Accessibility for Autm to type what you dictate") }
        if drafted { showHint("Reply drafted. Check it, then send it yourself") }
        if ok, !drafted, !rewrote, s.learnEdits { EditLearner.watch(text) }
        FileLog.write("dictation", "\(drafted ? "reply draft, " : rewrote ? "rewrite, " : "")\(text.split(separator: " ").count) words in \(String(format: "%.1f", seconds))s into \(dictationApp ?? "?")")
        DictationHistory.shared.add(.init(text: text, raw: heard, app: dictationApp, date: .now, seconds: seconds))
    }

    /// A reply is about to be pasted. In Mail's message view there's no field yet, so open Mail's own Reply (⌘R);
    /// anywhere else without a text field the draft goes on the clipboard instead. Returns false when nothing
    /// should be pasted. Nothing here ever presses Send.
    private func prepareReplyField(_ ctx: ScreenContext, _ draft: String) async -> Bool {
        if ctx.fieldIsText {
            guard ctx.fieldIsSingleLine else { return true }
            // a one-line box (Mail's To) is focused: a reply goes in the body, or nowhere
            let moved = await Task.detached(operation: { ScreenContext.focusBody(pid: ctx.pid) }).value
            FileLog.write("dictation", "one-line field in front; moved to the body: \(moved)")
            if moved {
                try? await Task.sleep(for: .milliseconds(250))
                return true
            }
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(draft, forType: .string)
            showHint("Click the reply box and paste. The draft is on your clipboard")
            return false
        }
        if ctx.bundleID == "com.apple.mail" {
            do { try Actions.key("cmd+r") } catch { return false }
            try? await Task.sleep(for: .milliseconds(1400))        // the reply window opens with the cursor in the body
            let now = await Task.detached { ScreenContext.read(maxChars: 200, maxNodes: 300, seconds: 0.5) }.value
            if now?.fieldIsText == true { return true }
        }
        // the tree may have filled in since dictation started: look again before giving up
        if let now = await Task.detached(operation: { ScreenContext.read(maxChars: 200, maxNodes: 300, seconds: 0.5) }).value,
           now.pid == ctx.pid, now.fieldIsText, !now.fieldIsSingleLine { return true }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(draft, forType: .string)
        FileLog.write("dictation", "reply draft put on the clipboard: no reply box in \(ctx.app ?? "?")")
        showHint("No reply box is open. The draft is on your clipboard")
        return false
    }

    private func resetDictation() {
        dictating = false
        state.dictating = false
        DictationLive.shared.phase = .idle
        DictationLive.shared.level = 0
        if state.voice != .armed && state.voice != .off {
            state.transcript = ""
            state.voice = .armed
            sendVoiceState(.armed)
            applyWake()
        }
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
