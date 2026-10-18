import AVFoundation
import os
import Speech

/// SpeechAnalyzer + SpeechTranscriber (macOS 26+): fully on-device, no Speech Recognition
/// permission needed. Volatile results give live partials; final results replace them.
@available(macOS 26, *)
nonisolated final class AnalyzerTranscriber: Transcriber, @unchecked Sendable {
    private static let log = Logger(subsystem: "autm", category: "speech")
    private let lock = NSLock()
    private var locale = Locale(identifier: "en-US")
    private var prepared = false
    private var analyzer: SpeechAnalyzer?
    private var targetFormat: AVAudioFormat?
    private var converter: AVAudioConverter?      // AnalyzerInputConverter is macOS 27+; this works on 26
    private var input: AsyncStream<AnalyzerInput>.Continuation?
    private var results: Task<String, Never>?

    func prepare() async throws {
        let wanted = HearingChoice.language.appleLocale
        var want = Locale(identifier: "en-US")
        if let l = await SpeechTranscriber.supportedLocale(equivalentTo: wanted) {
            want = l
        } else if let l = await SpeechTranscriber.supportedLocale(equivalentTo: Locale.current) {
            want = l
        }
        if lock.withLock({ prepared && self.locale == want }) { return }   // a new Language prepares again
        let locale = want
        let module = Self.module(locale)
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [module]) {
            try await request.downloadAndInstall()
        }
        // load the model now and keep it for the life of the app, so the first press streams instantly
        let warm = SpeechAnalyzer(modules: [module], options: Self.options)
        try await warm.prepareToAnalyze(in: await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [module]))
        await warm.cancelAndFinishNow()
        lock.withLock {
            self.locale = locale
            prepared = true
        }
    }

    func start(onText: @escaping @Sendable (String) -> Void) async throws {
        try await prepare()
        let locale = lock.withLock { self.locale }
        // Apple Dictation honors your Dictionary terms; Apple Speech (the default) doesn't take a vocabulary
        let dictation = HearingChoice.dictation
        let speech = dictation ? nil : Self.module(locale)
        let dict = dictation ? DictationTranscriber(locale: locale, contentHints: [.shortForm], transcriptionOptions: [],
                                                    reportingOptions: [.volatileResults], attributeOptions: []) : nil
        let modules: [any SpeechModule] = speech.map { [$0] } ?? dict.map { [$0] } ?? []
        if let dict, let request = try? await AssetInventory.assetInstallationRequest(supporting: [dict]) {
            try await request.downloadAndInstall()
        }
        let analyzer = SpeechAnalyzer(modules: modules, options: Self.options)
        if dictation {
            let context = AnalysisContext()
            context.contextualStrings[.general] = Array(SpeechVocabulary.terms.prefix(100))
            try? await analyzer.setContext(context)
        }
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: modules) else {
            throw VoiceError.noAudioFormat
        }
        try await analyzer.prepareToAnalyze(in: format)
        let (stream, continuation) = AsyncStream.makeStream(of: AnalyzerInput.self)

        let results = Task {
            var finalized = ""
            var volatile = ""
            func take(_ text: String, final: Bool) {
                if final {
                    finalized += text
                    volatile = ""
                } else {
                    volatile = text
                }
                onText(Self.clean(finalized + volatile))
            }
            do {
                if let speech {
                    for try await r in speech.results { take(String(r.text.characters), final: r.isFinal) }
                } else if let dict {
                    for try await r in dict.results { take(String(r.text.characters), final: r.isFinal) }
                }
            } catch {}
            return Self.clean(finalized + volatile)
        }

        lock.withLock {
            self.analyzer = analyzer
            self.targetFormat = format
            self.converter = nil
            self.input = continuation
            self.results = results
        }
        try await analyzer.start(inputSequence: stream)
    }

    func append(_ buffer: AVAudioPCMBuffer) {
        lock.withLock {
            guard let input, let converted = convert(buffer) else { return }
            input.yield(AnalyzerInput(buffer: converted))
        }
    }

    /// Resample/convert a mic buffer to the analyzer's format. Call with `lock` held.
    private func convert(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        guard let target = targetFormat else { return nil }
        if buffer.format == target { return buffer }
        if converter == nil || converter?.inputFormat != buffer.format {
            converter = AVAudioConverter(from: buffer.format, to: target)
        }
        guard let converter else { return nil }
        let ratio = target.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return nil }
        nonisolated(unsafe) var fed = false      // the input block runs synchronously inside convert
        var error: NSError?
        let status = converter.convert(to: out, error: &error) { _, outStatus in
            if fed {
                outStatus.pointee = .noDataNow
                return nil
            }
            fed = true
            outStatus.pointee = .haveData
            return buffer
        }
        return status == .error || out.frameLength == 0 ? nil : out
    }

    func finish() async -> String {
        let (analyzer, results) = lock.withLock { () -> (SpeechAnalyzer?, Task<String, Never>?) in
            // a beat of silence lets the final pass settle the last word instead of guessing at a cut-off
            if let input, let format = targetFormat, let silence = Self.silence(seconds: 0.4, format: format) {
                input.yield(AnalyzerInput(buffer: silence))
            }
            input?.finish()
            defer { self.analyzer = nil; converter = nil; targetFormat = nil; input = nil; self.results = nil }
            return (self.analyzer, self.results)
        }
        try? await analyzer?.finalizeAndFinishThroughEndOfInput()
        return await results?.value ?? ""
    }

    func cancel() {
        let analyzer = lock.withLock { () -> SpeechAnalyzer? in
            input?.finish()
            results?.cancel()
            defer { self.analyzer = nil; converter = nil; targetFormat = nil; input = nil; results = nil }
            return self.analyzer
        }
        Task { await analyzer?.cancelAndFinishNow() }
    }

    private static let options = SpeechAnalyzer.Options(priority: .userInitiated, modelRetention: .processLifetime)

    private static func silence(seconds: Double, format: AVAudioFormat) -> AVAudioPCMBuffer? {
        let frames = AVAudioFrameCount(format.sampleRate * seconds)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames) else { return nil }
        buffer.frameLength = frames      // freshly allocated buffers are zeroed
        return buffer
    }

    private static func module(_ locale: Locale) -> SpeechTranscriber {
        SpeechTranscriber(locale: locale, transcriptionOptions: [],
                          reportingOptions: [.volatileResults, .fastResults], attributeOptions: [])
    }

    private static func clean(_ s: String) -> String {
        s.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }
}
