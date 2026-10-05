import Foundation
import IOKit.pwr_mgt
import Observation

/// High Alert: keeps the Mac and its display awake (an IOKit power assertion, the same thing
/// `caffeinate -d` holds), for a while or until turned off. Shows as a coffee cup beside the notch.
@Observable
final class KeepAwake {
    static let shared = KeepAwake()

    /// When it lets go on its own; `.distantFuture` = until turned off. nil = off.
    private(set) var until: Date?
    var isOn: Bool { until != nil }

    @ObservationIgnored private var assertion: IOPMAssertionID = 0
    @ObservationIgnored private var timer: Task<Void, Never>?

    static let presets: [(String, TimeInterval?)] = [("30m", 30 * 60), ("1h", 3600), ("2h", 7200), ("∞", nil)]

    /// Stay awake for `seconds` (nil: until turned off).
    func start(for seconds: TimeInterval?) {
        stop()
        let ok = IOPMAssertionCreateWithName(kIOPMAssertionTypePreventUserIdleDisplaySleep as CFString,
                                             IOPMAssertionLevel(kIOPMAssertionLevelOn),
                                             "Autm High Alert" as CFString, &assertion)
        guard ok == kIOReturnSuccess else { return }
        until = seconds.map { .now.addingTimeInterval($0) } ?? .distantFuture
        if let seconds {
            timer = Task { [weak self] in
                try? await Task.sleep(for: .seconds(seconds))
                guard !Task.isCancelled else { return }
                self?.stop()
            }
        }
    }

    func toggle() { isOn ? stop() : start(for: nil) }

    func stop() {
        timer?.cancel()
        timer = nil
        if assertion != 0 {
            IOPMAssertionRelease(assertion)
            assertion = 0
        }
        until = nil
    }

    /// "1:24 left", "On", or nil while off.
    func remainingText(at now: Date = .now) -> String? {
        guard let until else { return nil }
        guard until != .distantFuture else { return "On" }
        let s = max(0, Int(until.timeIntervalSince(now)))
        return s >= 3600 ? String(format: "%d:%02d", s / 3600, (s % 3600) / 60) : "\(max(1, s / 60))m"
    }
}
