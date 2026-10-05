import AVFoundation
import os

/// Listens while you read from the teleprompter and hands each running transcript to the store,
/// which moves to where you are. On-device speech only; nothing is recorded or sent. Sessions
/// restart every ~50 s so recognizers with a time limit keep going.
@MainActor
final class PrompterListener {
    private static let log = Logger(subsystem: "autm", category: "prompter")
    private static let sessionLength: Duration = .seconds(50)

    private let store: PrompterStore
    private var capture: AudioCapture?
    private var transcriber: (any Transcriber)?
    private var loop: Task<Void, Never>?

    init(store: PrompterStore) {
        self.store = store
    }

    var isRunning: Bool { loop != nil }

    func start() {
        guard loop == nil else { return }
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            Self.log.info("no microphone access; steady speed instead")
            store.micFailed()
            return
        }
        let capture = AudioCapture()
        self.capture = capture
        loop = Task { [weak self] in
            await self?.run(capture)
        }
    }

    func stop() {
        loop?.cancel()
        loop = nil
        capture?.stop()
        capture = nil
        transcriber?.cancel()
        transcriber = nil
    }

    private func run(_ capture: AudioCapture) async {
        let box = TranscriberBox()
        do {
            try capture.start(sink: { buffer in box.current?.append(buffer) }, level: { _ in })
        } catch {
            Self.log.error("mic failed: \(error.localizedDescription, privacy: .public)")
            store.micFailed()
            stop()
            return
        }
        while !Task.isCancelled {
            let t = makeTranscriber()
            transcriber = t
            do {
                try await t.start { [weak self] text in
                    Task { @MainActor in self?.store.heard(text) }
                }
            } catch {
                Self.log.error("speech failed: \(error.localizedDescription, privacy: .public)")
                store.micFailed()
                break
            }
            box.current = t
            try? await Task.sleep(for: Self.sessionLength)
            box.current = nil
            t.cancel()
        }
        capture.stop()
    }
}

/// The transcriber the audio thread feeds; swapped between sessions.
nonisolated private final class TranscriberBox: @unchecked Sendable {
    private let lock = NSLock()
    private var _current: (any Transcriber)?
    var current: (any Transcriber)? {
        get { lock.withLock { _current } }
        set { lock.withLock { _current = newValue } }
    }
}
