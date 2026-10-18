import Foundation
import Observation

/// User voice preferences. `-AUTMWakeWord YES` on launch overrides the saved value.
@Observable
final class VoiceSettings {
    var wakeWordEnabled: Bool {
        didSet {
            UserDefaults.standard.set(wakeWordEnabled, forKey: Self.wakeKey)
            onChange?()
        }
    }

    /// Dim other audio (music, videos) while Autm listens. On unless turned off.
    var duckAudio: Bool {
        didSet { UserDefaults.standard.set(duckAudio, forKey: Self.duckKey) }
    }

    /// Menu bar › Pause listening: no push-to-talk, no wake word, until resumed (not saved).
    var paused = false {
        didSet { onChange?() }
    }

    /// When Autm talks back.
    enum TalkBack: String, CaseIterable, Identifiable {
        case off, answers, everything
        var id: String { rawValue }
        var title: String {
            switch self {
            case .off: "Off"
            case .answers: "Answers"
            case .everything: "Everything"
            }
        }
        var detail: String {
            switch self {
            case .off: "Autm stays quiet; everything shows in the notch"
            case .answers: "Says the answer when you ask out loud (“what’s the weather”)"
            case .everything: "Also says what it did and asks its questions out loud, for anything you asked by voice"
            }
        }
    }

    /// How Autm sounds: a voice, a pace and a pitch.
    enum Style: String, CaseIterable, Identifiable {
        case calm, warm, bright, brisk
        var id: String { rawValue }
        var title: String { rawValue.capitalized }
        var detail: String {
            switch self {
            case .calm: "Unhurried, a little lower"
            case .warm: "Natural and friendly"
            case .bright: "Lighter and lively"
            case .brisk: "Quick, for short answers"
            }
        }
        var symbol: String {
            switch self {
            case .calm: "moon.stars.fill"
            case .warm: "sun.max.fill"
            case .bright: "sparkles"
            case .brisk: "hare.fill"
            }
        }
        /// Which of the installed voices (best first) it uses, and how it speaks.
        var voiceRank: Int { switch self { case .calm: 0; case .warm: 1; case .bright: 2; case .brisk: 0 } }
        var rate: Float { switch self { case .calm: 0.92; case .warm: 1.0; case .bright: 1.05; case .brisk: 1.22 } }
        var pitch: Float { switch self { case .calm: 0.94; case .warm: 1.0; case .bright: 1.12; case .brisk: 1.02 } }
    }

    var talkBack: TalkBack {
        didSet { UserDefaults.standard.set(talkBack.rawValue, forKey: Self.talkKey) }
    }
    var style: Style {
        didSet { UserDefaults.standard.set(style.rawValue, forKey: Self.styleKey) }
    }
    /// A specific installed voice instead of the style's pick (nil = the style decides).
    var voiceID: String? {
        didSet { UserDefaults.standard.set(voiceID, forKey: Self.voiceKey) }
    }
    /// Speed on top of the style: 0.8 ... 1.3.
    var speed: Double {
        didSet { UserDefaults.standard.set(speed, forKey: Self.speedKey) }
    }

    /// Which engine turns speech into text (Settings › Voice › Hearing).
    var hearing: SpeechEngine {
        didSet {
            UserDefaults.standard.set(hearing.rawValue, forKey: Self.hearingKey)
            HearingChoice.set(hearing)
        }
    }

    /// The language you speak: picks Parakeet or Whisper, and how Whisper writes it.
    var language: SpeechLanguage {
        didSet {
            UserDefaults.standard.set(language.rawValue, forKey: Self.languageKey)
            HearingChoice.set(language)
        }
    }

    /// Use Apple's live transcript when the engine fails or is unsure (below `fallbackFloor`).
    var fallbackToApple: Bool {
        didSet { UserDefaults.standard.set(fallbackToApple, forKey: Self.fallbackKey) }
    }
    /// The engine's confidence below which Apple's transcript wins (engines that report one).
    var fallbackFloor: Double {
        didSet { UserDefaults.standard.set(fallbackFloor, forKey: Self.floorKey) }
    }
    /// Who listens for the wake word. Apple unless Whistle proves good enough (Settings › Voice).
    var wakeEngine: WakeEngine {
        didSet {
            UserDefaults.standard.set(wakeEngine.rawValue, forKey: Self.wakeEngineKey)
            onChange?()
        }
    }

    @ObservationIgnored var onChange: (() -> Void)?

    private static let wakeKey = "AUTMWakeWord"
    private static let duckKey = "AUTMDuckAudio"
    private static let hearingKey = "voice.hearing", languageKey = "voice.language"
    private static let fallbackKey = "voice.fallbackToApple", floorKey = "voice.fallbackFloor", wakeEngineKey = "voice.wakeEngine"
    private static let talkKey = "voice.talkBack", styleKey = "voice.style", voiceKey = "voice.id", speedKey = "voice.speed"

    init() {
        let d = UserDefaults.standard
        wakeWordEnabled = d.bool(forKey: Self.wakeKey)
        duckAudio = d.object(forKey: Self.duckKey) as? Bool ?? true
        // before modes there was one switch (Settings › Notch › Speak answers)
        let legacy = d.object(forKey: "AUTMSpeakAnswers") as? Bool
        talkBack = TalkBack(rawValue: d.string(forKey: Self.talkKey) ?? "") ?? (legacy == false ? .off : .answers)
        style = Style(rawValue: d.string(forKey: Self.styleKey) ?? "") ?? .warm
        voiceID = d.string(forKey: Self.voiceKey)
        speed = d.object(forKey: Self.speedKey) as? Double ?? 1
        hearing = SpeechEngine(rawValue: d.string(forKey: Self.hearingKey) ?? "") ?? .local
        language = SpeechLanguage(rawValue: d.string(forKey: Self.languageKey) ?? "") ?? .auto
        fallbackToApple = d.object(forKey: Self.fallbackKey) as? Bool ?? true
        fallbackFloor = d.object(forKey: Self.floorKey) as? Double ?? 0.6
        let wake = WakeEngine(rawValue: d.string(forKey: Self.wakeEngineKey) ?? "") ?? .apple
        wakeEngine = WakeEngine.whistleReady ? wake : .apple
        HearingChoice.set(hearing)
        HearingChoice.set(language)
    }
}
