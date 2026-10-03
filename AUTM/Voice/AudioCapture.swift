import AVFoundation

/// Microphone tap. Buffers arrive on a realtime audio thread, so this type is nonisolated;
/// callers hop to the main actor themselves.
nonisolated final class AudioCapture: @unchecked Sendable {
    typealias Sink = @Sendable (AVAudioPCMBuffer) -> Void
    typealias LevelSink = @Sendable (Double) -> Void

    private let engine = AVAudioEngine()
    private let lock = NSLock()
    private var sink: Sink?
    private var levelSink: LevelSink?
    private var routeObserver: NSObjectProtocol?

    func start(sink: @escaping Sink, level: @escaping LevelSink) throws {
        lock.withLock {
            self.sink = sink
            self.levelSink = level
        }
        try startEngine()
        // headphones plugged in, etc.: rebuild the tap and keep going (spec 7.8)
        routeObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil
        ) { [weak self] _ in
            try? self?.startEngine()
        }
    }

    func stop() {
        if let routeObserver { NotificationCenter.default.removeObserver(routeObserver) }
        routeObserver = nil
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        lock.withLock {
            sink = nil
            levelSink = nil
        }
    }

    private func startEngine() throws {
        let input = engine.inputNode
        input.removeTap(onBus: 0)
        let format = input.outputFormat(forBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard let self, let copy = Self.copy(buffer) else { return }
            let (sink, levelSink) = self.lock.withLock { (self.sink, self.levelSink) }
            sink?(copy)
            levelSink?(Self.level(of: copy))
        }
        engine.prepare()
        try engine.start()
    }

    /// 0...1 loudness for the meter: RMS in dB, -50 dB -> 0, -10 dB -> 1.
    static func level(of buffer: AVAudioPCMBuffer) -> Double {
        guard let data = buffer.floatChannelData, buffer.frameLength > 0 else { return 0 }
        let n = Int(buffer.frameLength)
        var sum: Float = 0
        for i in 0..<n { sum += data[0][i] * data[0][i] }
        let rms = sqrt(sum / Float(n))
        let db = 20 * log10(max(rms, 1e-7))
        return Double(min(1, max(0, (db + 50) / 40)))
    }

    /// Tap buffers may be reused by the engine; hand out our own copy.
    static func copy(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        guard let out = AVAudioPCMBuffer(pcmFormat: buffer.format, frameCapacity: buffer.frameLength) else { return nil }
        out.frameLength = buffer.frameLength
        let channels = Int(buffer.format.channelCount)
        let frames = Int(buffer.frameLength)
        if let src = buffer.floatChannelData, let dst = out.floatChannelData {
            for c in 0..<channels { dst[c].update(from: src[c], count: frames) }
        } else if let src = buffer.int16ChannelData, let dst = out.int16ChannelData {
            for c in 0..<channels { dst[c].update(from: src[c], count: frames) }
        } else {
            return nil
        }
        return out
    }
}
