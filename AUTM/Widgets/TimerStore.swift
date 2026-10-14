import AppKit
import Foundation
import Observation

struct NotchTimer: Identifiable, Equatable {
    let id = UUID()
    var label: String
    /// Pomodoro focus: when it ends, a break of this length starts on its own.
    var breakAfter: TimeInterval?
    /// Part of the Pomodoro session (its focus and break timers).
    var isPomodoro = false
    var duration: TimeInterval
    var ends: Date
    /// Set while paused: what was left when it stopped.
    var pausedRemaining: TimeInterval?

    var isPaused: Bool { pausedRemaining != nil }
    /// "Pasta", "Focus"; a timer nobody named is just "Timer" (its label is its length, "5:00").
    var name: String { label == TimerStore.format(duration) ? "Timer" : label }

    func remaining(at now: Date = .now) -> TimeInterval {
        pausedRemaining ?? max(0, ends.timeIntervalSince(now))
    }

    func progress(at now: Date = .now) -> Double {
        duration > 0 ? 1 - remaining(at: now) / duration : 1
    }
}

/// Countdown timers. A finished timer chimes and peeks the notch.
@Observable
final class TimerStore {
    private(set) var timers: [NotchTimer] = []
    /// Counting up since this moment (minus pauses); nil when no stopwatch runs.
    private(set) var stopwatchStart: Date?
    private(set) var stopwatchPaused: TimeInterval?
    @ObservationIgnored var onFinish: ((NotchTimer) -> Void)?
    @ObservationIgnored private var ticker: Task<Void, Never>?

    /// The running timer that ends first (the one the closed notch shows).
    var soonest: NotchTimer? {
        timers.filter { !$0.isPaused }.min { $0.ends < $1.ends }
    }

    static let presets: [TimeInterval] = [60, 5 * 60, 10 * 60, 25 * 60]

    @discardableResult
    func start(seconds: TimeInterval, label: String? = nil) -> NotchTimer {
        let t = NotchTimer(label: label ?? Self.format(seconds), duration: seconds,
                           ends: .now.addingTimeInterval(seconds))
        timers.append(t)
        tick()
        return t
    }

    func togglePause(_ id: UUID) {
        guard let i = timers.firstIndex(where: { $0.id == id }) else { return }
        if let left = timers[i].pausedRemaining {
            timers[i].ends = .now.addingTimeInterval(left)
            timers[i].pausedRemaining = nil
        } else {
            timers[i].pausedRemaining = timers[i].remaining()
        }
        tick()
    }

    /// Cancelling a Pomodoro phase ends the whole session, so it doesn't sit half-alive with no timer.
    func cancel(_ id: UUID) {
        if timers.first(where: { $0.id == id })?.isPomodoro == true { stopPomodoro(); return }
        timers.removeAll { $0.id == id }
    }

    func cancelAll() {
        timers.removeAll()
        session = nil
    }

    /// The timer a single big display shows, whoever started it (you, Clef or a Pomodoro): the running
    /// one that ends first, else a paused one.
    var featured: NotchTimer? { soonest ?? timers.first }

    /// The timer whose label matches what was said, else the one ending first (Clef: "pause the pasta timer").
    func find(_ label: String?) -> NotchTimer? {
        let needle = label?.lowercased().trimmingCharacters(in: .whitespaces) ?? ""
        if !needle.isEmpty, let t = timers.first(where: { $0.label.lowercased().contains(needle) }) { return t }
        return timers.filter { !$0.isPaused }.min { $0.ends < $1.ends } ?? timers.first
    }

    /// Pause (or resume) by name. Returns the timer, or nil if none fits.
    func setPaused(_ paused: Bool, label: String?) -> NotchTimer? {
        let pool = timers.filter { $0.isPaused != paused }
        let needle = label?.lowercased() ?? ""
        guard let t = pool.first(where: { needle.isEmpty || $0.label.lowercased().contains(needle) }) ?? pool.first
        else { return nil }
        togglePause(t.id)
        return timers.first { $0.id == t.id }
    }

    // MARK: Pomodoro: focus, break, repeat for a number of rounds

    struct Pomodoro: Equatable {
        var focus: TimeInterval
        var rest: TimeInterval
        var rounds: Int
        var round = 1
        var resting = false
    }

    private(set) var session: Pomodoro?
    var pomodoroTimer: NotchTimer? { timers.first(where: \.isPomodoro) }

    @discardableResult
    func pomodoro(focus: TimeInterval, rest: TimeInterval, rounds: Int = 4) -> NotchTimer {
        stopPomodoro()
        session = Pomodoro(focus: focus, rest: rest, rounds: max(1, rounds))
        return startPhase()
    }

    @discardableResult
    private func startPhase() -> NotchTimer {
        guard let s = session else { return start(seconds: 60) }
        let length = s.resting ? s.rest : s.focus
        var t = NotchTimer(label: s.resting ? "Break" : "Focus", duration: length, ends: .now.addingTimeInterval(length))
        t.isPomodoro = true
        timers.append(t)
        tick()
        return t
    }

    /// The phase ended (or you skipped it): focus -> break -> next round, until the rounds are done.
    private func advancePomodoro() {
        guard var s = session else { return }
        if s.resting {
            s.round += 1
            s.resting = false
            if s.round > s.rounds { session = nil; return }
        } else {
            s.resting = true
        }
        session = s
        startPhase()
    }

    func skipPhase() {
        timers.removeAll(where: \.isPomodoro)
        advancePomodoro()
    }

    func stopPomodoro() {
        timers.removeAll(where: \.isPomodoro)
        session = nil
    }

    // MARK: stopwatch

    var stopwatchRunning: Bool { stopwatchStart != nil && stopwatchPaused == nil }

    func elapsed(at now: Date = .now) -> TimeInterval {
        stopwatchPaused ?? stopwatchStart.map { now.timeIntervalSince($0) } ?? 0
    }

    func startStopwatch() {
        if let paused = stopwatchPaused {                     // resume where it stopped
            stopwatchStart = .now.addingTimeInterval(-paused)
            stopwatchPaused = nil
        } else if stopwatchStart == nil {
            stopwatchStart = .now
        }
    }

    func pauseStopwatch() {
        guard stopwatchRunning else { return }
        stopwatchPaused = elapsed()
    }

    /// Stops and clears it; returns how long it ran.
    @discardableResult
    func stopStopwatch() -> TimeInterval? {
        guard stopwatchStart != nil else { return nil }
        let e = elapsed()
        stopwatchStart = nil
        stopwatchPaused = nil
        return e
    }

    var summary: String {
        guard let t = soonest else { return timers.isEmpty ? "No timers running" : "Your timers are paused" }
        return "\(t.label) timer, \(Self.spoken(t.remaining())) left"
    }

    private func tick() {
        guard ticker == nil else { return }
        ticker = Task { [weak self] in
            while let self, !Task.isCancelled, !self.timers.isEmpty {
                let now = Date.now
                let done = self.timers.filter { !$0.isPaused && $0.ends <= now }
                if !done.isEmpty {
                    self.timers.removeAll { t in done.contains { $0.id == t.id } }
                    for t in done {
                        if UserDefaults.standard.object(forKey: "AUTMTimerSound") as? Bool ?? true { NSSound(named: "Glass")?.play() }
                        self.onFinish?(t)
                        if t.isPomodoro { self.advancePomodoro() }
                        else if let rest = t.breakAfter { self.start(seconds: rest, label: "Break") }
                    }
                }
                try? await Task.sleep(for: .milliseconds(250))
            }
            self?.ticker = nil
        }
    }

    /// 5:00, 1:02:03
    static func format(_ seconds: TimeInterval) -> String {
        let s = Int(seconds.rounded(.up))
        let h = s / 3600, m = s % 3600 / 60, sec = s % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, sec) : String(format: "%d:%02d", m, sec)
    }

    /// For the closed notch's wing: "5:00", "59:59", then "3h25" (h:mm:ss doesn't fit beside the notch).
    static func short(_ seconds: TimeInterval) -> String {
        let s = Int(seconds.rounded(.up))
        return s >= 3600 ? String(format: "%dh%02d", s / 3600, s % 3600 / 60) : format(seconds)
    }

    /// "4 minutes", "30 seconds"
    static func spoken(_ seconds: TimeInterval) -> String {
        let f = DateComponentsFormatter()
        f.unitsStyle = .full
        f.allowedUnits = seconds >= 3600 ? [.hour, .minute] : seconds >= 60 ? [.minute] : [.second]
        return f.string(from: seconds.rounded(.up)) ?? format(seconds)
    }
}
