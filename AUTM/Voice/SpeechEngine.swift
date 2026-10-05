import Foundation

/// Every speech-to-text engine Autm can use (Settings › Voice › Hearing). Apple's run live in the app;
/// the others get each utterance when you finish speaking (on this Mac in the MLX backend, or a cloud API).
enum SpeechEngine: String, CaseIterable, Identifiable, Codable {
    case appleSpeech, appleDictation, parakeet, whisper, openai, groq, elevenlabs, gemini, deepgram

    var id: String { rawValue }

    var title: String {
        switch self {
        case .appleSpeech: "Apple Speech"
        case .appleDictation: "Apple Dictation"
        case .parakeet: "Parakeet"
        case .whisper: "Whisper"
        case .openai: "OpenAI"
        case .groq: "Groq"
        case .elevenlabs: "ElevenLabs Scribe"
        case .gemini: "Google Gemini"
        case .deepgram: "Deepgram Nova-3"
        }
    }

    var detail: String {
        switch self {
        case .appleSpeech: "On this Mac, live. The default"
        case .appleDictation: "On this Mac, live; understands your Terms"
        case .parakeet: "On this Mac (NVIDIA Parakeet v3, MLX): fastest, 25 languages"
        case .whisper: "On this Mac (Whisper large-v3 turbo, MLX): most languages"
        case .openai: "gpt-4o-transcribe, or any OpenAI-compatible server"
        case .groq: "Whisper large-v3 turbo on Groq: very fast, cheap"
        case .elevenlabs: "Scribe: accurate, many languages"
        case .gemini: "Gemini audio understanding"
        case .deepgram: "Nova-3: fast and accurate"
        }
    }

    var onDevice: Bool { [.appleSpeech, .appleDictation, .parakeet, .whisper].contains(self) }
    /// Runs in the app as you speak (live words in the notch); the rest transcribe when you stop.
    var live: Bool { self == .appleSpeech || self == .appleDictation }
    /// Dictionary Terms reach the engine itself (corrections always apply afterwards).
    var supportsTerms: Bool { [.appleDictation, .whisper, .openai, .groq, .gemini, .deepgram].contains(self) }
    var needsKey: Bool { !onDevice }
}


/// The hearing engine, readable off the main thread (the transcribers run there).
nonisolated enum HearingChoice {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var engine: SpeechEngine = .appleSpeech
    static var current: SpeechEngine { lock.withLock { engine } }
    static var dictation: Bool { current == .appleDictation }
    static func set(_ e: SpeechEngine) { lock.withLock { engine = e } }
}
