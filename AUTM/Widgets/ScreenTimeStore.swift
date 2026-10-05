import AppKit
import CoreGraphics
import Foundation
import Observation

nonisolated struct ScreenDay: Codable, Equatable, Sendable {
    var apps: [String: Double] = [:]          // bundle id -> seconds in front
    var hours = Array(repeating: 0.0, count: 24)
    var total: Double { apps.values.reduce(0, +) }
}

struct AppTime: Identifiable, Equatable {
    var id: String { bundleID }
    let bundleID: String
    let name: String
    let seconds: Double
}

/// Screen time, counted by Autm itself: which app is in front, while you're actually there (no
/// input for 2 minutes, a locked screen or sleep pauses it). macOS's own Screen Time database
/// needs Full Disk Access, so this needs no permission at all. One small JSON file per day in
/// Application Support/Autm/screentime, kept 30 days; nothing leaves the Mac.
@Observable
final class ScreenTimeStore {
    private(set) var today = ScreenDay()
    private(set) var yesterday = ScreenDay()
    /// Totals for the last 7 days, oldest first (today last).
    private(set) var week: [Double] = Array(repeating: 0, count: 7)

    @ObservationIgnored private var current: (bundleID: String, since: Date)?
    @ObservationIgnored private var paused = false
    @ObservationIgnored private var dayKey = ScreenTimeStore.key(for: .now)
    @ObservationIgnored private var observers: [NSObjectProtocol] = []
    @ObservationIgnored private var ticker: Task<Void, Never>?
    @ObservationIgnored private let folder = AppFiles.url("screentime")

    static let idleLimit: TimeInterval = 120
    private static let ignored: Set<String> = ["com.apple.loginwindow", "com.apple.ScreenSaver.Engine",
                                               Bundle.main.bundleIdentifier ?? "com.autm.app"]

    func start() {
        guard ticker == nil else { return }
        load()
        let ws = NSWorkspace.shared.notificationCenter
        observers.append(ws.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil,
                                        queue: .main) { [weak self] note in
            let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
            MainActor.assumeIsolated { self?.switchTo(app?.bundleIdentifier) }
        })
        for name in [NSWorkspace.screensDidSleepNotification, NSWorkspace.willSleepNotification,
                     NSWorkspace.sessionDidResignActiveNotification] {
            observers.append(ws.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.pause(at: .now) }
            })
        }
        for name in [NSWorkspace.screensDidWakeNotification, NSWorkspace.didWakeNotification,
                     NSWorkspace.sessionDidBecomeActiveNotification] {
            observers.append(ws.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.resume() }
            })
        }
        let dist = DistributedNotificationCenter.default()
        observers.append(dist.addObserver(forName: .init("com.apple.screenIsLocked"), object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.pause(at: .now) }
        })
        observers.append(dist.addObserver(forName: .init("com.apple.screenIsUnlocked"), object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.resume() }
        })
        switchTo(NSWorkspace.shared.frontmostApplication?.bundleIdentifier)
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(15))
                self?.tick()
            }
        }
    }

    // MARK: reading

    func top(_ n: Int) -> [AppTime] {
        today.apps.sorted { $0.value > $1.value }.prefix(n).map { bid, s in
            AppTime(bundleID: bid, name: Self.name(of: bid), seconds: s)
        }
    }

    var summary: String {
        let total = today.total
        guard total >= 60 else { return "Hardly any screen time yet today" }
        var s = "\(Self.duration(total)) of screen time today"
        if let first = top(1).first { s += ", mostly \(first.name) (\(Self.duration(first.seconds)))" }
        let y = yesterday.total
        if y >= 60 {
            let diff = total - y
            s += abs(diff) < 300 ? ", about the same as yesterday"
                : diff > 0 ? ", \(Self.duration(diff)) more than yesterday" : ", \(Self.duration(-diff)) less than yesterday"
        }
        return s
    }

    static func name(of bundleID: String) -> String {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else {
            return bundleID.components(separatedBy: ".").last ?? bundleID
        }
        return FileManager.default.displayName(atPath: url.path).replacingOccurrences(of: ".app", with: "")
    }

    static func icon(of bundleID: String) -> NSImage? {
        NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID).map { NSWorkspace.shared.icon(forFile: $0.path) }
    }

    /// "3h 12m", "45m", "30s"
    static func duration(_ s: Double) -> String {
        let m = Int(s / 60)
        if m >= 60 { return "\(m / 60)h \(m % 60)m" }
        return m > 0 ? "\(m)m" : "\(Int(s))s"
    }

    // MARK: counting

    private func switchTo(_ bundleID: String?) {
        let now = Date.now
        close(at: now)
        guard !paused, let bundleID, !Self.ignored.contains(bundleID) else { return }
        current = (bundleID, now)
    }

    private func pause(at end: Date) {
        close(at: end)
        paused = true
        save()
    }

    private func resume() {
        guard paused else { return }
        paused = false
        switchTo(NSWorkspace.shared.frontmostApplication?.bundleIdentifier)
    }

    /// Every 15 s: bank the running app's time (so the widget is live), pause when you've stepped
    /// away, resume when you're back, and roll over at midnight.
    private func tick() {
        let idle = CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!)
        if !paused, idle > Self.idleLimit {
            pause(at: .now.addingTimeInterval(-idle))
            return
        }
        if paused, idle < 5 { resume() }
        let app = current?.bundleID
        close(at: .now)
        if let app, !paused { current = (app, .now) }
        save()
    }

    /// Add the running segment to its day(s), split by hour.
    private func close(at end: Date) {
        guard let (bid, start) = current, end > start else { current = nil; return }
        current = nil
        let cal = Calendar.current
        var t = start
        while t < end {
            let hourEnd = cal.dateInterval(of: .hour, for: t)?.end ?? end
            let chunk = min(hourEnd, end).timeIntervalSince(t)
            let key = Self.key(for: t)
            if key != dayKey { rollOver(to: key) }
            today.apps[bid, default: 0] += chunk
            today.hours[cal.component(.hour, from: t)] += chunk
            week[6] = today.total
            t = min(hourEnd, end)
        }
    }

    private func rollOver(to key: String) {
        save()
        yesterday = today
        today = ScreenDay()
        dayKey = key
        week = Array(week.dropFirst()) + [0]
        prune()
    }

    // MARK: files

    private static func key(for date: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }

    private func file(_ key: String) -> URL { folder.appendingPathComponent("\(key).json") }

    private func read(_ key: String) -> ScreenDay {
        guard let data = try? Data(contentsOf: file(key)),
              let day = try? JSONDecoder().decode(ScreenDay.self, from: data) else { return ScreenDay() }
        return day
    }

    private func load() {
        let cal = Calendar.current
        today = read(dayKey)
        yesterday = read(Self.key(for: cal.date(byAdding: .day, value: -1, to: .now) ?? .now))
        week = (0..<7).reversed().map { back in
            back == 0 ? today.total : read(Self.key(for: cal.date(byAdding: .day, value: -back, to: .now) ?? .now)).total
        }
    }

    private func save() {
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try JSONEncoder().encode(today).write(to: file(dayKey), options: .atomic)
        } catch {
            NSLog("screen time: save failed: \(error)")
        }
    }

    private func prune() {
        let cutoff = Self.key(for: Calendar.current.date(byAdding: .day, value: -30, to: .now) ?? .now)
        for url in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        where url.deletingPathExtension().lastPathComponent < cutoff {
            try? FileManager.default.removeItem(at: url)
        }
    }
}
