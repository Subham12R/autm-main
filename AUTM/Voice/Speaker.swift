import AVFoundation

/// Autm's voice, on-device. The style (Settings › Voice) picks one of the installed voices for your
/// language (premium, then enhanced, then the default) and how fast and high it speaks; a specific
/// voice can be chosen instead.
final class Speaker: NSObject, AVSpeechSynthesizerDelegate {
    private let synth = AVSpeechSynthesizer()
    private let settings: VoiceSettings
    private var finished: (() -> Void)?
    private(set) var lastSpoke = Date.distantPast

    init(settings: VoiceSettings) {
        self.settings = settings
        super.init()
        synth.delegate = self
    }

    /// Installed voices for your language, best first.
    static var voices: [AVSpeechSynthesisVoice] {
        let lang = AVSpeechSynthesisVoice.currentLanguageCode()
        let prefix = String(lang.prefix(2))
        let all = AVSpeechSynthesisVoice.speechVoices().filter { $0.language.hasPrefix(prefix) }
        let rank: (AVSpeechSynthesisVoice) -> Int = { v in
            (v.quality == .premium ? 0 : v.quality == .enhanced ? 1 : 2) * 2 + (v.language == lang ? 0 : 1)
        }
        // novelty voices (Bells, Bubbles, Zarvox...) sound like effects, not an assistant
        return all.filter { !$0.voiceTraits.contains(.isNoveltyVoice) }.sorted { rank($0) < rank($1) }
    }

    var voice: AVSpeechSynthesisVoice? {
        if let id = settings.voiceID, let v = AVSpeechSynthesisVoice(identifier: id) { return v }
        let all = Self.voices
        guard !all.isEmpty else { return AVSpeechSynthesisVoice(language: AVSpeechSynthesisVoice.currentLanguageCode()) }
        return all[min(settings.style.voiceRank, all.count - 1)]
    }

    /// Says `text`; `then` runs when it's done (or stopped).
    func say(_ text: String, style: VoiceSettings.Style? = nil, then: (() -> Void)? = nil) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { then?(); return }
        stop()
        let s = style ?? settings.style
        let u = AVSpeechUtterance(string: text)
        if let style, settings.voiceID == nil {
            let all = Self.voices
            u.voice = all.isEmpty ? voice : all[min(style.voiceRank, all.count - 1)]
        } else {
            u.voice = voice
        }
        u.rate = min(AVSpeechUtteranceMaximumSpeechRate,
                     AVSpeechUtteranceDefaultSpeechRate * s.rate * Float(settings.speed))
        u.pitchMultiplier = s.pitch
        finished = then
        lastSpoke = .now
        synth.speak(u)
    }

    /// You started talking: stop mid-word.
    func stop() {
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
    }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) { done() }
    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel u: AVSpeechUtterance) { done() }

    nonisolated private func done() {
        Task { @MainActor in
            lastSpoke = .now
            let f = finished
            finished = nil
            f?()
        }
    }
}
