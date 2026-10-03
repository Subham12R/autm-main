import AVFoundation
import os

/// Always-on wake word (spec 7.4): continuous on-device transcription, phrase matching on
/// the rolling text, then the command until a pause. One session per command; idle sessions
/// are recycled so the transcript (and memory) stays small.
final class WakeListener {
    var onTrigger: (() -> Void)?
    var onCommandText: ((String) -> Void)?
    /// Final command text (empty means nothing was said after the phrase).
    var onCommand: ((String) -> Void)?
    var onLevel: ((Double) -> Void)?

    var detector: any WakeWordDetector = PhraseWakeDetector()
    private(set) var isRunning = false

    private let log = Logger(subsystem: "autm", category: "wake")
    private let capture = AudioCapture()
    private let transcriber = makeTranscriber()
    private var session = 0
    private var sessionStart = Date()
    private var triggeredAt: Date?
    private var lastActivity = Date()
    private var command = ""
    private var cooldownUntil = Date.distantPast
    private var monitor: Task<Void, Never>?
    private var usesMic = true

    private static let endpointSilence = 1.2      // spec 7.5
    private static let noSpeechTimeout = 5.0
    private static let maxUtterance = 30.0
    private static let recycleAfter = 50.0        // restart idle sessions before they get long
    private static let cooldown = 2.0

    func start() {
        guard !isRunning else { return }
        isRunning = true
        usesMic = true
        Task { await beginSession() }
    }

    func stop() {
        isRunning = false
        session += 1
        monitor?.cancel()
        capture.stop()
        transcriber.cancel()
        triggeredAt = nil
    }

    // MARK: Session

    private func beginSession() async {
        guard isRunning else { return }
        session += 1
        let id = session
        triggeredAt = nil
        command = ""
        do {
            try await transcriber.start(onText: textSink(session: id))
            if usesMic {
                try capture.start(sink: { [transcriber] in transcriber.append($0) }, level: levelSink(session: id))
            }
        } catch {
            log.error("wake session failed: \(String(describing: error), privacy: .public)")
            isRunning = false
            return
        }
        sessionStart = Date()
        monitor?.cancel()
        monitor = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(200))
                await self?.tick(session: id)
            }
        }
    }

    private func tick(session id: Int) async {
        guard id == session, isRunning else { return }
        let now = Date()
        if let triggeredAt {
            let elapsed = now.timeIntervalSince(triggeredAt)
            if elapsed > Self.maxUtterance
                || (command.isEmpty && elapsed > Self.noSpeechTimeout)
                || (!command.isEmpty && now.timeIntervalSince(lastActivity) > Self.endpointSilence) {
                await endpoint(session: id)
            }
        } else if now.timeIntervalSince(sessionStart) > Self.recycleAfter {
            recycle()
        }
    }

    /// Pause after the command: finalize for the most accurate text, hand it off, start fresh.
    private func endpoint(session id: Int) async {
        monitor?.cancel()
        session += 1                       // ignore late callbacks from this session
        capture.stop()
        let final = await transcriber.finish()
        let words = final.split(whereSeparator: \.isWhitespace).map(String.init)
        let normalized = words.map { Self.normalizeWord($0) }
        let text: String
        if let end = detector.match(in: normalized, window: normalized.count) {
            text = words[min(end, words.count)...].joined(separator: " ")
        } else {
            text = command                 // final pass lost the phrase; trust the live text
        }
        triggeredAt = nil
        cooldownUntil = Date().addingTimeInterval(Self.cooldown)
        onCommand?(Self.trimLeadingPunctuation(text))
        if isRunning && usesMic { await beginSession() }
    }

    private func recycle() {
        monitor?.cancel()
        capture.stop()
        transcriber.cancel()
        Task { await beginSession() }
    }

    // MARK: Callbacks

    private func heard(_ text: String, session id: Int) {
        guard id == session, isRunning else { return }
        let words = text.split(whereSeparator: \.isWhitespace).map(String.init)
        let normalized = words.map { Self.normalizeWord($0) }
        if triggeredAt == nil {
            guard Date() >= cooldownUntil, let end = detector.match(in: normalized, window: 8) else { return }
            triggeredAt = Date()
            lastActivity = Date()
            log.info("wake phrase heard")
            onTrigger?()
            updateCommand(words: words, from: end)
        } else if let end = detector.match(in: normalized, window: normalized.count) {
            updateCommand(words: words, from: end)
        }
    }

    private func updateCommand(words: [String], from end: Int) {
        let text = Self.trimLeadingPunctuation(words[min(end, words.count)...].joined(separator: " "))
        guard text != command else { return }
        command = text
        lastActivity = Date()
        onCommandText?(text)
    }

    private func level(_ value: Double, session id: Int) {
        guard id == session, triggeredAt != nil else { return }
        if value > 0.35 { lastActivity = Date() }    // still talking, even if no new words yet
        onLevel?(value)
    }

    private func textSink(session id: Int) -> @Sendable (String) -> Void {
        { [weak self] text in
            guard let self else { return }
            Task { @MainActor in self.heard(text, session: id) }
        }
    }

    private func levelSink(session id: Int) -> @Sendable (Double) -> Void {
        { [weak self] value in
            guard let self else { return }
            Task { @MainActor in self.level(value, session: id) }
        }
    }

    private static func normalizeWord(_ w: String) -> String {
        w.lowercased().filter { $0.isLetter || $0.isNumber }
    }

    private static func trimLeadingPunctuation(_ s: String) -> String {
        s.trimmingCharacters(in: CharacterSet.punctuationCharacters.union(.whitespaces))
    }

    // MARK: Test hook

    #if DEBUG
    /// Run one session from an audio file instead of the mic, then a stretch of silence so the
    /// endpoint fires on its own.
    func feed(file url: URL) async {
        guard let file = try? AVAudioFile(forReading: url) else { return }
        isRunning = true
        usesMic = false
        await beginSession()
        let id = session
        let format = file.processingFormat
        let chunk = AVAudioFrameCount(format.sampleRate / 10)
        var silenceLeft = 40                                  // up to 4 s after the audio ends
        // runs until the endpoint fires (session changes) or the silence runs out
        while isRunning, session == id, silenceLeft > 0 {
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: chunk) else { break }
            if (try? file.read(into: buffer, frameCount: chunk)) == nil || buffer.frameLength == 0 {
                buffer.frameLength = chunk                    // zeroed: silence
                silenceLeft -= 1
            }
            transcriber.append(buffer)
            level(AudioCapture.level(of: buffer), session: id)
            try? await Task.sleep(for: .milliseconds(100))
        }
        if session == id { log.info("feed: no wake phrase heard") }
        stop()
    }
    #endif
}
