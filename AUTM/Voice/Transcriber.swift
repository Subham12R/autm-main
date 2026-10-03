import AVFoundation

/// On-device speech to text. `append` is called from the audio thread.
nonisolated protocol Transcriber: AnyObject, Sendable {
    /// One-time setup (e.g. downloading the on-device model). Safe to call again.
    func prepare() async throws
    /// Begin a new utterance; `onText` gets the running transcript (any thread).
    func start(onText: @escaping @Sendable (String) -> Void) async throws
    func append(_ buffer: AVAudioPCMBuffer)
    /// End of speech: finalize and return the full text.
    func finish() async -> String
    func cancel()
}

/// SpeechAnalyzer on macOS 26+, on-device SFSpeechRecognizer before that (spec section 2).
func makeTranscriber() -> any Transcriber {
    if #available(macOS 26, *) {
        return AnalyzerTranscriber()
    }
    return LegacyTranscriber()
}
