import AVFoundation

/// Autm's voice, on-device. The style (Settings › Voice) picks one of the installed voices for your
/// language (premium, then enhanced, then the default) and how fast and high it speaks; a specific
/// voice can be chosen instead.
final class Speaker: NSObject, AVSpeechSynthesizerDelegate, AVAudioPlayerDelegate {
    private let synth = AVSpeechSynthesizer()
    private var player: AVAudioPlayer?
    private var generation = 0
    /// Another voice engine (Piper, Kokoro, cloud): text -> audio file from the backend, nil if it failed.
    static var synthesize: ((String, Double) async -> URL?)?
    private let settings: VoiceSettings
    private var finished: (() -> Void)?
    private(set) var lastSpoke = Date.distantPast
    /// When something other than a quick "On it" was last said (answers and summaries go by this).
    private(set) var lastAnswer = Date.distantPast
    /// true while a sentence is being said, false when it ends (the cloud pulses with it).
    var onSpeaking: ((Bool) -> Void)?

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

    /// What Autm says the moment a spoken request will take a while (VoiceOS-style), so you know
    /// it heard you. Cached per voice, so it plays instantly even with a cloud voice.
    static let acknowledgements = ["On it.", "Sure, one sec.", "Okay."]

    func acknowledge() {
        say(Self.acknowledgements.randomElement() ?? "On it.", ack: true)
    }

    /// Fetch the acknowledgements once for the current voice (call after the voice changes).
    func prepareAcknowledgements() {
        guard ModelSettings.shared.voiceEngine != .apple, let synthesize = Self.synthesize else { return }
        Task { @MainActor in
            for text in Self.acknowledgements where Self.cached(text) == nil {
                if let url = await synthesize(text, Double(settings.style.rate) * settings.speed) { Self.keep(url, for: text) }
            }
        }
    }

    private static var cacheFolder: URL {
        let url = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Autm/voice", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    private static func cacheName(_ text: String) -> String {
        let m = ModelSettings.shared
        let key = "\(m.voiceEngine.rawValue)-\(m.voiceID)-\(text)"
        return String(key.unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? Character($0) : "_" }) + ".audio"
    }

    private static func cached(_ text: String) -> URL? {
        let url = cacheFolder.appendingPathComponent(cacheName(text))
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    private static func keep(_ url: URL, for text: String) {
        let dest = cacheFolder.appendingPathComponent(cacheName(text))
        try? FileManager.default.removeItem(at: dest)
        try? FileManager.default.copyItem(at: url, to: dest)
    }

    /// Says `text`; `then` runs when it's done (or stopped).
    func say(_ text: String, style: VoiceSettings.Style? = nil, ack: Bool = false, then: (() -> Void)? = nil) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { then?(); return }
        stop()
        onSpeaking?(true)
        if !ack { lastAnswer = .now }
        if ModelSettings.shared.voiceEngine != .apple, let synthesize = Self.synthesize {
            generation += 1
            let mine = generation
            finished = then
            lastSpoke = .now
            if ack, let url = Self.cached(text), let p = try? AVAudioPlayer(contentsOf: url) {
                p.delegate = self
                player = p
                p.play()
                return
            }
            let speed = Double((style ?? settings.style).rate) * settings.speed
            Task { @MainActor in
                let url = await synthesize(text, speed)
                guard mine == generation else { return }              // stopped or replaced meanwhile
                if ack, let url { Self.keep(url, for: text) }
                if let url, let p = try? AVAudioPlayer(contentsOf: url) {
                    p.delegate = self
                    player = p
                    p.play()
                    onSpeaking?(true)
                } else {
                    finished = then
                    speakApple(text, style: style, then: then)        // the engine failed: Apple's voice says it
                }
            }
            return
        }
        speakApple(text, style: style, then: then)
    }

    private func speakApple(_ text: String, style: VoiceSettings.Style?, then: (() -> Void)?) {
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
        generation += 1
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        if player?.isPlaying == true { player?.stop(); done() }
        player = nil
    }

    nonisolated func audioPlayerDidFinishPlaying(_ p: AVAudioPlayer, successfully flag: Bool) { done() }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) { done() }
    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel u: AVSpeechUtterance) { done() }

    nonisolated private func done() {
        Task { @MainActor in
            lastSpoke = .now
            if !(synth.isSpeaking || player?.isPlaying == true) { onSpeaking?(false) }   // not a stop() before the next sentence
            let f = finished
            finished = nil
            f?()
        }
    }
}
