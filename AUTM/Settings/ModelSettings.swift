import Foundation
import Observation

/// A talk-back voice engine (Settings › Voice).
enum VoiceEngine: String, CaseIterable, Identifiable, Codable {
    case apple, piper, kokoro, xai, openai, elevenlabs, gemini, cartesia

    var id: String { rawValue }
    var title: String {
        switch self {
        case .apple: "Apple"
        case .piper: "Piper"
        case .kokoro: "Kokoro"
        case .openai: "OpenAI"
        case .elevenlabs: "ElevenLabs"
        case .gemini: "Google Gemini"
        case .cartesia: "Cartesia"
        case .xai: "xAI Grok"
        }
    }
    var detail: String {
        switch self {
        case .apple: "On this Mac, built in"
        case .piper: "On this Mac: natural, tiny, CPU only (lowest system use)"
        case .kokoro: "On this Mac: the most natural local voice (GPU)"
        case .openai: "gpt-4o-mini-tts voices"
        case .elevenlabs: "Flash v2.5: the most natural voices"
        case .gemini: "Gemini TTS voices"
        case .cartesia: "Sonic: the fastest (~40 ms)"
        case .xai: "Grok voices: warm and quick, the ones VoiceOS uses"
        }
    }
    var onDevice: Bool { self == .apple || self == .piper || self == .kokoro }
    var voices: [String] {
        switch self {
        case .piper: ["en_US-lessac-medium", "en_US-amy-medium", "en_US-ryan-high", "en_GB-alba-medium", "en_US-hfc_female-medium"]
        case .kokoro: ["af_heart", "af_bella", "af_nicole", "am_michael", "am_fenrir", "bf_emma", "bm_george"]
        case .openai: ["coral", "alloy", "ash", "echo", "sage", "shimmer", "verse"]
        case .gemini: ["Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]
        case .xai: ["eve", "ara", "leo", "rex", "sal"]
        case .elevenlabs, .cartesia, .apple: []
        }
    }
}

/// The voices Autm hears and speaks with (everything that thinks runs on this Mac: Kev decides, Qwen
/// writes and sees). Cloud voice keys live in the Keychain (`Secrets`), one per provider.
@Observable
final class ModelSettings {
    static let shared = ModelSettings()

    var voiceEngine: VoiceEngine { didSet { save() } }
    var voiceID: String { didSet { save() } }
    /// Cloud speech-to-text model overrides, by engine ("" = the engine's default).
    var hearingModel: [String: String] { didSet { save() } }
    @ObservationIgnored var onChange: (() -> Void)?

    private init() {
        let d = UserDefaults.standard
        voiceEngine = VoiceEngine(rawValue: d.string(forKey: "voice.engine") ?? "") ?? .apple
        voiceID = d.string(forKey: "voice.engineVoice") ?? ""
        hearingModel = (d.dictionary(forKey: "voice.hearingModel") as? [String: String]) ?? [:]
    }

    private func save() {
        let d = UserDefaults.standard
        d.set(voiceEngine.rawValue, forKey: "voice.engine")
        d.set(voiceID, forKey: "voice.engineVoice")
        d.set(hearingModel, forKey: "voice.hearingModel")
    }

    // MARK: to the backend

    /// Settings › Connectors: one Composio key for Gmail, Outlook and Slack (your own; Autm is open source).
    static let composioAccount = "connect.composio"

    /// Your dictionary and connector key, sent to the backend on connect and when either changes.
    func config() -> ProviderConfig {
        ProviderConfig(terms: DictionaryStore.shared.terms, composioKey: Secrets.get(Self.composioAccount))
    }

    /// Speech to text for engines that aren't Apple's.
    func hearingProvider(_ e: SpeechEngine) -> Provider {
        let kind: ProviderKind = switch e {
        case .local: .local
        case .parakeet: .parakeet
        case .whisper: .whisper
        case .whistle: .whistle
        case .openai: .openai
        case .groq: .groq
        case .elevenlabs: .elevenlabs
        case .gemini: .gemini
        case .deepgram: .deepgram
        case .appleSpeech, .appleDictation: .apple
        }
        return Provider(kind: kind, baseUrl: nil, apiKey: e.needsKey ? Secrets.get("speech.\(e.rawValue)") : nil,
                        model: hearingModel[e.rawValue]?.nilIfEmpty, voice: nil)
    }

    func voiceProvider() -> Provider {
        Provider(kind: ProviderKind(rawValue: voiceEngine.rawValue) ?? .local, baseUrl: nil,
                 apiKey: voiceEngine.onDevice ? nil : Secrets.get("voice.\(voiceEngine.rawValue)"),
                 model: nil, voice: voiceID.nilIfEmpty)
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}
