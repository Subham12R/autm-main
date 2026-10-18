import Foundation
import Observation

/// Where a text model comes from (Settings › Models). OpenAI-compatible presets only fill in the address.
enum TextPreset: String, CaseIterable, Identifiable, Codable {
    case onDevice, claudeCLI, codexCLI, geminiCLI, openai, anthropic, groq, openrouter, gemini, lmstudio, ollama, custom

    var id: String { rawValue }
    var title: String {
        switch self {
        case .onDevice: "None picked yet"
        case .claudeCLI: "Claude sign-in (Claude Code)"
        case .codexCLI: "ChatGPT sign-in (Codex)"
        case .geminiCLI: "Google sign-in (Gemini CLI)"
        case .openai: "OpenAI"
        case .anthropic: "Claude (Anthropic)"
        case .groq: "Groq"
        case .openrouter: "OpenRouter"
        case .gemini: "Google Gemini"
        case .lmstudio: "LM Studio (local)"
        case .ollama: "Ollama (local)"
        case .custom: "Other OpenAI-compatible"
        }
    }
    /// The backend's provider kind.
    var kind: ProviderKind {
        switch self {
        case .onDevice: .local
        case .claudeCLI: .claudeCli
        case .codexCLI: .codexCli
        case .geminiCLI: .geminiCli
        case .anthropic: .anthropic
        case .groq: .groq
        case .gemini: .gemini
        default: .openai
        }
    }
    var baseURL: String {
        switch self {
        case .openai: "https://api.openai.com/v1"
        case .groq: "https://api.groq.com/openai/v1"
        case .openrouter: "https://openrouter.ai/api/v1"
        case .gemini: "https://generativelanguage.googleapis.com/v1beta/openai/"
        case .lmstudio: "http://localhost:1234/v1"
        case .ollama: "http://localhost:11434/v1"
        default: ""
        }
    }
    var defaultModel: String {
        switch self {
        case .openai: "gpt-4o-mini"
        case .anthropic: "claude-opus-5-5"
        case .groq: "llama-3.3-70b-versatile"
        case .openrouter: "openai/gpt-4o-mini"
        case .gemini: "gemini-2.5-flash"
        case .lmstudio, .ollama, .custom: ""
        case .onDevice, .claudeCLI, .codexCLI, .geminiCLI: ""
        }
    }
    /// Uses a command line you're signed in to on this Mac: your subscription, no key, text only.
    var isCLI: Bool { self == .claudeCLI || self == .codexCLI || self == .geminiCLI }
    var needsKey: Bool { ![.onDevice, .lmstudio, .ollama].contains(self) && !isCLI }
    var isLocalServer: Bool { self == .lmstudio || self == .ollama }
}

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

/// Which models write, see, hear and speak. Keys live in the Keychain (`Secrets`), one per provider.
@Observable
final class ModelSettings {
    static let shared = ModelSettings()

    struct Choice: Codable, Equatable {
        var preset: TextPreset = .onDevice
        var baseURL = ""
        var model = ""
    }

    var writer: Choice { didSet { save(); onChange?() } }
    var eyes: Choice { didSet { save(); onChange?() } }
    var voiceEngine: VoiceEngine { didSet { save() } }
    var voiceID: String { didSet { save() } }
    /// Cloud speech-to-text model overrides, by engine ("" = the engine's default).
    var hearingModel: [String: String] { didSet { save() } }
    @ObservationIgnored var onChange: (() -> Void)?

    private init() {
        let d = UserDefaults.standard
        let dec = { (k: String) in (d.data(forKey: k)).flatMap { try? JSONDecoder().decode(Choice.self, from: $0) } }
        writer = dec("models.writer") ?? Choice()
        eyes = dec("models.eyes") ?? Choice()
        voiceEngine = VoiceEngine(rawValue: d.string(forKey: "voice.engine") ?? "") ?? .apple
        voiceID = d.string(forKey: "voice.engineVoice") ?? ""
        hearingModel = (d.dictionary(forKey: "voice.hearingModel") as? [String: String]) ?? [:]
    }

    private func save() {
        let d = UserDefaults.standard
        d.set(try? JSONEncoder().encode(writer), forKey: "models.writer")
        d.set(try? JSONEncoder().encode(eyes), forKey: "models.eyes")
        d.set(voiceEngine.rawValue, forKey: "voice.engine")
        d.set(voiceID, forKey: "voice.engineVoice")
        d.set(hearingModel, forKey: "voice.hearingModel")
    }

    // MARK: to the backend

    static func keyAccount(_ preset: TextPreset) -> String { "text.\(preset.rawValue)" }
    /// Settings › Connectors: one Composio key for Gmail, Outlook and Slack.
    static let composioAccount = "connect.composio"

    func provider(_ c: Choice) -> Provider {
        let p = c.preset
        return Provider(kind: p.kind, baseUrl: (c.baseURL.isEmpty ? p.baseURL : c.baseURL).nilIfEmpty,
                        apiKey: p.needsKey ? Secrets.get(Self.keyAccount(p)) : nil,
                        model: (c.model.isEmpty ? p.defaultModel : c.model).nilIfEmpty, voice: nil)
    }

    func config() -> ProviderConfig {
        ProviderConfig(writer: provider(writer), eyes: provider(eyes), terms: DictionaryStore.shared.terms,
                       composioKey: Secrets.get(Self.composioAccount))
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
