import AVFoundation
import Speech

/// macOS 14-25: SFSpeechRecognizer forced on-device. Needs Speech Recognition permission.
nonisolated final class LegacyTranscriber: Transcriber, @unchecked Sendable {
    private let lock = NSLock()
    private let recognizer = SFSpeechRecognizer(locale: .current) ?? SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var latest = ""
    private var isDone = false
    private var waiter: CheckedContinuation<String, Never>?

    func prepare() async throws {
        guard let recognizer, recognizer.supportsOnDeviceRecognition else { throw VoiceError.onDeviceUnavailable }
    }

    func start(onText: @escaping @Sendable (String) -> Void) async throws {
        try await prepare()
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.contextualStrings = Array(SpeechVocabulary.terms.prefix(100))   // your Dictionary terms
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        lock.withLock {
            latest = ""
            isDone = false
            self.request = request
        }
        task = recognizer?.recognitionTask(with: request) { [weak self] result, error in
            guard let self else { return }
            if let result {
                let text = result.bestTranscription.formattedString
                self.lock.withLock { self.latest = text }
                onText(text)
            }
            if error != nil || result?.isFinal == true { self.complete() }
        }
    }

    func append(_ buffer: AVAudioPCMBuffer) {
        lock.withLock { request }?.append(buffer)
    }

    func finish() async -> String {
        lock.withLock { request }?.endAudio()
        // final result usually lands within a second; don't hang if it never does
        DispatchQueue.global().asyncAfter(deadline: .now() + 2) { [weak self] in self?.complete() }
        return await withCheckedContinuation { cont in
            let ready: String? = lock.withLock {
                if isDone { return latest }
                waiter = cont
                return nil
            }
            if let ready { cont.resume(returning: ready) }
        }
    }

    func cancel() {
        task?.cancel()
        complete()
    }

    private func complete() {
        let (waiter, text) = lock.withLock { () -> (CheckedContinuation<String, Never>?, String) in
            isDone = true
            defer { self.waiter = nil; request = nil }
            return (self.waiter, latest)
        }
        waiter?.resume(returning: text)
    }
}
