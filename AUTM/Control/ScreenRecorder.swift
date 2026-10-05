import AVFoundation
import AppKit
import Observation
import ScreenCaptureKit

/// Records the main display (ScreenCaptureKit into an H.264 movie), with pause, restart, stop and
/// discard. Autm's own windows (the notch) are left out of the picture. Finished recordings go to
/// ~/Movies and onto the Shelf.
@Observable
final class ScreenRecorder: NSObject {
    static let shared = ScreenRecorder()

    enum Phase: Equatable { case idle, starting, recording, paused }

    private(set) var phase: Phase = .idle
    /// Seconds recorded so far (pauses don't count), as of `tickAt`.
    private(set) var recorded: TimeInterval = 0
    private(set) var lastError: String?
    /// Where finished recordings are announced (the Shelf adds them).
    @ObservationIgnored var onSaved: ((URL) -> Void)?

    var isActive: Bool { phase != .idle }

    @ObservationIgnored private var stream: SCStream?
    @ObservationIgnored nonisolated(unsafe) private var writer: AVAssetWriter?
    @ObservationIgnored nonisolated(unsafe) private var input: AVAssetWriterInput?
    @ObservationIgnored private var file: URL?
    @ObservationIgnored nonisolated private let queue = DispatchQueue(label: "autm.screen-recorder")
    // timing, touched only on `queue`
    @ObservationIgnored nonisolated(unsafe) private var started = false
    @ObservationIgnored nonisolated(unsafe) private var pausedNow = false
    @ObservationIgnored nonisolated(unsafe) private var offset = CMTime.zero
    @ObservationIgnored nonisolated(unsafe) private var lastPTS = CMTime.invalid
    @ObservationIgnored nonisolated(unsafe) private var resumeGap = false
    @ObservationIgnored nonisolated(unsafe) private var firstPTS = CMTime.invalid
    @ObservationIgnored private var clock: Task<Void, Never>?
    @ObservationIgnored private var segmentStart: Date?
    @ObservationIgnored private var before: TimeInterval = 0

    /// Elapsed recording time right now.
    func elapsed(at now: Date = .now) -> TimeInterval {
        before + (phase == .recording ? segmentStart.map { now.timeIntervalSince($0) } ?? 0 : 0)
    }

    // MARK: Controls

    func start() {
        guard phase == .idle else { return }
        phase = .starting
        lastError = nil
        Task { @MainActor in
            do {
                try await begin()
                phase = .recording
                before = 0
                segmentStart = .now
            } catch {
                phase = .idle
                lastError = "Allow Screen Recording for Autm in Privacy & Security"
                NSLog("recorder: \(error)")
            }
        }
    }

    func togglePause() {
        switch phase {
        case .recording:
            before = elapsed()
            segmentStart = nil
            phase = .paused
            queue.async { self.pausedNow = true }
        case .paused:
            segmentStart = .now
            phase = .recording
            queue.async {
                self.pausedNow = false
                self.resumeGap = true
            }
        default: break
        }
    }

    /// Throw this take away and start again.
    func restart() {
        Task { @MainActor in
            await finish(keep: false)
            start()
        }
    }

    func stop() { Task { @MainActor in await finish(keep: true) } }
    func discard() { Task { @MainActor in await finish(keep: false) } }

    // MARK: Capture

    private func begin() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else {
            throw NSError(domain: "autm.recorder", code: 1)
        }
        let me = content.applications.filter { $0.bundleIdentifier == Bundle.main.bundleIdentifier }
        let filter = SCContentFilter(display: display, excludingApplications: me, exceptingWindows: [])
        let scale = NSScreen.main?.backingScaleFactor ?? 2
        let config = SCStreamConfiguration()
        config.width = Int(CGFloat(display.width) * scale) & ~1
        config.height = Int(CGFloat(display.height) * scale) & ~1
        config.minimumFrameInterval = CMTime(value: 1, timescale: 60)
        config.showsCursor = true
        config.queueDepth = 6

        let dir = FileManager.default.urls(for: .moviesDirectory, in: .userDomainMask)[0]
        let stamp = Date.now.formatted(.dateTime.year().month(.twoDigits).day(.twoDigits).hour().minute().second())
            .replacingOccurrences(of: "/", with: "-").replacingOccurrences(of: ":", with: ".")
        let url = ShelfActions.free(dir.appendingPathComponent("Autm Recording \(stamp).mov"))
        let w = try AVAssetWriter(outputURL: url, fileType: .mov)
        let i = AVAssetWriterInput(mediaType: .video, outputSettings: [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: config.width,
            AVVideoHeightKey: config.height,
            AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: config.width * config.height * 6],
        ])
        i.expectsMediaDataInRealTime = true
        w.add(i)
        guard w.startWriting() else { throw w.error ?? NSError(domain: "autm.recorder", code: 2) }

        queue.sync {
            started = false
            pausedNow = false
            offset = .zero
            lastPTS = .invalid
            resumeGap = false
            firstPTS = .invalid
        }
        let s = SCStream(filter: filter, configuration: config, delegate: nil)
        try s.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        try await s.startCapture()
        stream = s
        writer = w
        input = i
        file = url
    }

    private func finish(keep: Bool) async {
        guard phase != .idle else { return }
        let s = stream, w = writer, i = input, url = file
        stream = nil; writer = nil; input = nil; file = nil
        phase = .idle
        before = 0
        segmentStart = nil
        try? await s?.stopCapture()
        let wroteAnything = queue.sync { started }
        if let w, wroteAnything {
            i?.markAsFinished()
            await w.finishWriting()
        } else {
            w?.cancelWriting()
        }
        guard let url else { return }
        if keep && wroteAnything && FileManager.default.fileExists(atPath: url.path) {
            onSaved?(url)
        } else {
            try? FileManager.default.removeItem(at: url)
        }
    }
}

extension ScreenRecorder: SCStreamOutput {
    nonisolated func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sample.isValid, let input, let writer else { return }
        // ScreenCaptureKit also sends status-only buffers (no new pixels): skip those
        guard let info = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
              let raw = info.first?[.status] as? Int, SCFrameStatus(rawValue: raw) == .complete else { return }
        let pts = sample.presentationTimeStamp
        if pausedNow { return }
        if resumeGap, lastPTS.isValid {              // skip the paused stretch
            offset = offset + (pts - lastPTS) - CMTime(value: 1, timescale: 60)
            resumeGap = false
        }
        lastPTS = pts
        let t = pts - offset
        if !started {
            writer.startSession(atSourceTime: t)
            started = true
        }
        guard input.isReadyForMoreMediaData else { return }
        if offset == .zero {
            input.append(sample)
        } else {
            var timing = CMSampleTimingInfo(duration: sample.duration, presentationTimeStamp: t, decodeTimeStamp: .invalid)
            var copy: CMSampleBuffer?
            CMSampleBufferCreateCopyWithNewTiming(allocator: nil, sampleBuffer: sample, sampleTimingEntryCount: 1,
                                                  sampleTimingArray: &timing, sampleBufferOut: &copy)
            if let copy { input.append(copy) }
        }
    }
}
