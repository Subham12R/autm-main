import Foundation

/// Every speech-to-text engine Autm can use (Settings › Voice › Hearing). Apple's run live in the app;
/// the others get each utterance when you finish speaking (on this Mac in the MLX backend, or a cloud API).
enum SpeechEngine: String, CaseIterable, Identifiable, Codable {
    case local, appleSpeech, appleDictation, parakeet, whisper, whistle, openai, groq, elevenlabs, gemini, deepgram

    var id: String { rawValue }

    var title: String {
        switch self {
        case .local: "Parakeet + Whisper"
        case .appleSpeech: "Apple Speech"
        case .appleDictation: "Apple Dictation"
        case .parakeet: "Parakeet"
        case .whisper: "Whisper"
        case .whistle: "Whistle"
        case .openai: "OpenAI"
        case .groq: "Groq"
        case .elevenlabs: "ElevenLabs Scribe"
        case .gemini: "Google Gemini"
        case .deepgram: "Deepgram Nova-3"
        }
    }

    var detail: String {
        switch self {
        case .local: "On this Mac: Parakeet for English, Whisper for Indian English, Hindi, Hinglish and other Indian languages. Picks by your Language"
        case .appleSpeech: "On this Mac, live"
        case .appleDictation: "On this Mac, live; understands your Terms"
        case .parakeet: "On this Mac (NVIDIA Parakeet v3, MLX): fastest, 25 languages"
        case .whisper: "On this Mac (Whisper large-v3 turbo, MLX): most languages"
        case .whistle: "On this Mac (Cactus Whistle, 17 MB, on Needle's engine): quick, 7 languages, says how sure it is"
        case .openai: "gpt-4o-transcribe, or any OpenAI-compatible server"
        case .groq: "Whisper large-v3 turbo on Groq: very fast, cheap"
        case .elevenlabs: "Scribe: accurate, many languages"
        case .gemini: "Gemini audio understanding"
        case .deepgram: "Nova-3: fast and accurate"
        }
    }

    var onDevice: Bool { [.local, .appleSpeech, .appleDictation, .parakeet, .whisper, .whistle].contains(self) }
    /// Runs in the app as you speak (live words in the notch); the rest transcribe when you stop.
    var live: Bool { self == .appleSpeech || self == .appleDictation }
    /// Dictionary Terms reach the engine itself (corrections always apply afterwards).
    var supportsTerms: Bool { [.local, .appleDictation, .whisper, .whistle, .openai, .groq, .gemini, .deepgram].contains(self) }
    var needsKey: Bool { !onDevice }
}


/// What an engine heard: its text, how sure it was (0...1, when it says), or why it failed.
struct Heard: Sendable, Equatable {
    var text: String
    var confidence: Double?
    var error: String?

    /// The text to use, given Apple's live transcript: the engine's, unless it failed or was unsure and
    /// falling back is on (then Apple's). With falling back off, a failure leaves nothing rather than
    /// quietly switching engines.
    static func choose(_ heard: Heard?, apple: String, fallback: Bool, floor: Double) -> (text: String, used: String) {
        guard let heard else { return (apple, "apple") }
        if heard.error != nil { return fallback ? (apple, "apple: engine failed") : ("", "engine failed") }
        if let c = heard.confidence, c < floor, fallback, !apple.isEmpty { return (apple, "apple: engine unsure") }
        if heard.text.isEmpty { return fallback ? (apple, "apple: engine heard nothing") : ("", "engine heard nothing") }
        return (heard.text, "engine")
    }
}

/// Which engine listens for "Hey Autm" (its own setting: the command engine can differ).
enum WakeEngine: String, CaseIterable, Identifiable {
    case apple, whistle
    var id: String { rawValue }
    var title: String { self == .apple ? "Apple Speech" : "Whistle" }
    /// Whistle listens for the wake word only once it hears commands as well as Apple does. In the voice
    /// eval (backend/autm/voice/eval.py, 100 clips, 10 voices, noise / phone / quiet mics) it didn't yet:
    /// 33% word errors against Apple's 22%, so it can't be picked here until a re-run says otherwise.
    static let whistleReady = false
    static func detail(_ e: WakeEngine) -> String {
        switch e {
        case .apple: whistleReady ? "Listens on this Mac for “Hey Autm”" : "Stays on Apple: Whistle missed more words in testing"
        case .whistle: "Whistle listens for “Hey Autm”"
        }
    }
}

/// The hearing engine, readable off the main thread (the transcribers run there).
nonisolated enum HearingChoice {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var engine: SpeechEngine = .local
    nonisolated(unsafe) private static var lang: SpeechLanguage = .auto
    static var current: SpeechEngine { lock.withLock { engine } }
    static var language: SpeechLanguage { lock.withLock { lang } }
    static var dictation: Bool { current == .appleDictation }
    static func set(_ e: SpeechEngine) { lock.withLock { engine = e } }
    static func set(_ l: SpeechLanguage) { lock.withLock { lang = l } }
}

/// The language you speak (Settings › Dictation › Language). Picks the local engine and tells it how you
/// talk: Indian English and Hinglish get Whisper with a prompt in that style, so names and words come
/// out spelled the way you'd type them.
enum SpeechLanguage: String, CaseIterable, Identifiable, Codable {
    case auto, en, enIN = "en-IN", hinglish, hi, bn, ta, te, mr, gu, kn, ml, pa, ur

    var id: String { rawValue }
    var title: String {
        switch self {
        case .auto: "Automatic"
        case .en: "English"
        case .enIN: "English (India)"
        case .hinglish: "Hinglish (Roman letters)"
        case .hi: "Hindi (हिन्दी)"
        case .bn: "Bengali (বাংলা)"
        case .ta: "Tamil (தமிழ்)"
        case .te: "Telugu (తెలుగు)"
        case .mr: "Marathi (मराठी)"
        case .gu: "Gujarati (ગુજરાતી)"
        case .kn: "Kannada (ಕನ್ನಡ)"
        case .ml: "Malayalam (മലയാളം)"
        case .pa: "Punjabi (ਪੰਜਾਬੀ)"
        case .ur: "Urdu (اردو)"
        }
    }
    /// Sent with each recording; nil lets the engine detect it.
    var code: String? { self == .auto ? nil : rawValue }
    /// Apple's live words while you talk, in the closest locale it has.
    var appleLocale: Locale {
        switch self {
        case .auto: .current
        case .en: Locale(identifier: "en-US")
        case .enIN, .hinglish: Locale(identifier: "en-IN")
        default: Locale(identifier: "\(rawValue)-IN")
        }
    }
}
