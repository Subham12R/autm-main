import Foundation
import SQLite3
import Observation
import Security

nonisolated struct UsageLimit: Identifiable, Equatable, Sendable {
    var id: String { name }
    let name: String                 // "5-hour", "Weekly", "Premium requests"
    let used: Double                 // 0...1
    let resets: Date?
    let asOf: Date?                  // when this was read (local logs can be old)
}

nonisolated struct ProviderUsage: Identifiable, Equatable, Sendable {
    let id: String                   // claude | codex | copilot
    let name: String
    var plan: String?
    var todayTokens = 0
    var monthTokens = 0
    var todayCost: Double?           // estimated from list prices (Claude only)
    var monthCost: Double?
    var daily: [Int] = []            // tokens per day, last 14 days, oldest first
    var limits: [UsageLimit] = []
    var note: String?                // where the numbers came from, or why they're missing
}

/// AI coding usage, read on this Mac: Claude Code's and Codex's session logs (tokens per message,
/// Codex's own plan limits). With Settings › AI Usage › "Plan limits from the cloud" on, also asks
/// Anthropic and GitHub for plan limits using the sign-in their CLIs already saved. Nothing is sent
/// anywhere else.
@Observable
final class UsageStore {
    private(set) var providers: [ProviderUsage] = []
    private(set) var loading = false
    private(set) var updated: Date?

    @ObservationIgnored private let settings: HubSettings

    init(settings: HubSettings) {
        self.settings = settings
    }

    var todayCost: Double { providers.compactMap(\.todayCost).reduce(0, +) }
    var monthCost: Double { providers.compactMap(\.monthCost).reduce(0, +) }

    func refreshIfNeeded() async {
        if let updated, Date.now.timeIntervalSince(updated) < 120 { return }
        await refresh()
    }

    func refresh() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        let cloud = settings.cloudUsage
        var found = await Task.detached(priority: .utility) {
            UsageScan.local() + [UsageScan.cursorLocal(), UsageScan.antigravityLocal()].compactMap { $0 }
        }.value
        if cloud {
            if let i = found.firstIndex(where: { $0.id == "cursor" }), let limit = await UsageScan.cursorCloud() {
                found[i].limits = [limit]
                found[i].note = nil
            }
            if let i = found.firstIndex(where: { $0.id == "claude" }), let limits = await UsageScan.claudeCloud() {
                found[i].limits = limits.limits
                found[i].plan = limits.plan ?? found[i].plan
            }
            if let copilot = await UsageScan.copilotCloud() {
                if let i = found.firstIndex(where: { $0.id == "copilot" }) {
                    var merged = copilot
                    merged.todayTokens = max(copilot.todayTokens, found[i].todayTokens)
                    found[i] = merged
                } else {
                    found.append(copilot)
                }
            }
        }
        providers = found
        updated = .now
    }

    var summary: String {
        guard !providers.isEmpty else { return "I couldn't find any Claude Code or Codex usage on this Mac" }
        return providers.map { p in
            var s = "\(p.name): \(Self.tokens(p.todayTokens)) tokens today"
            if let c = p.todayCost, c > 0.005 { s += String(format: ", about $%.2f", c) }
            if let l = p.limits.max(by: { $0.used < $1.used }) { s += ", \(l.name.lowercased()) limit \(Int(l.used * 100)) percent used" }
            return s
        }.joined(separator: ". ")
    }

    static func tokens(_ n: Int) -> String {
        switch n {
        case 1_000_000...: String(format: "%.1fM", Double(n) / 1_000_000)
        case 1_000...: String(format: "%.0fK", Double(n) / 1_000)
        default: "\(n)"
        }
    }
}

/// Parsed lines per file, kept until the file's size or date changes.
nonisolated final class LineCache: @unchecked Sendable {
    private let lock = NSLock()
    private var entries: [String: (stamp: String, lines: [[String: Any]])] = [:]

    func get(_ path: String, stamp: String, needle: String) -> [[String: Any]]? {
        lock.lock(); defer { lock.unlock() }
        guard let e = entries[path + "\u{0}" + needle], e.stamp == stamp else { return nil }
        return e.lines
    }

    func set(_ path: String, stamp: String, needle: String, lines: [[String: Any]]) {
        lock.lock(); defer { lock.unlock() }
        entries[path + "\u{0}" + needle] = (stamp, lines)
    }
}

// MARK: scanning (off the main thread)

nonisolated enum UsageScan {
    static let days = 30

    static func local() -> [ProviderUsage] {
        [claude(), codex(), copilotLocal()].compactMap { $0 }
    }

    /// The Copilot CLI's own store (~/.copilot/data.db): context tokens per session today, when it records them.
    static func copilotLocal() -> ProviderUsage? {
        let db = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".copilot/data.db")
        guard FileManager.default.fileExists(atPath: db.path) else { return nil }
        var today = 0
        var handle: OpaquePointer?
        if sqlite3_open_v2(db.path, &handle, SQLITE_OPEN_READONLY, nil) == SQLITE_OK {
            let start = Int64(Calendar.current.startOfDay(for: .now).timeIntervalSince1970 * 1000)
            var stmt: OpaquePointer?
            let sql = "select coalesce(sum(t), 0) from (select max(current_tokens) t from session_context_usage where ts_ms >= ? group by session_id)"
            if sqlite3_prepare_v2(handle, sql, -1, &stmt, nil) == SQLITE_OK {
                sqlite3_bind_int64(stmt, 1, start)
                if sqlite3_step(stmt) == SQLITE_ROW { today = Int(sqlite3_column_int64(stmt, 0)) }
            }
            sqlite3_finalize(stmt)
        }
        sqlite3_close(handle)
        return ProviderUsage(id: "copilot", name: "Copilot", plan: nil, todayTokens: today, todayCost: nil, monthCost: nil,
                             daily: [], limits: [], note: "Copilot CLI, ~/.copilot")
    }

    private static let iso: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    private static func date(_ s: String?) -> Date? {
        guard let s else { return nil }
        return iso.date(from: s) ?? ISO8601DateFormatter().date(from: s)
    }

    /// Day index: 0 = today, 1 = yesterday...
    private static func dayIndex(_ d: Date, cal: Calendar = .current) -> Int {
        cal.dateComponents([.day], from: cal.startOfDay(for: d), to: cal.startOfDay(for: .now)).day ?? 99
    }

    private static func files(under root: URL, since: Date) -> [URL] {
        guard let e = FileManager.default.enumerator(at: root, includingPropertiesForKeys: [.contentModificationDateKey],
                                                     options: [.skipsHiddenFiles]) else { return [] }
        return e.compactMap { $0 as? URL }.filter {
            $0.pathExtension == "jsonl" &&
                ((try? $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast) >= since
        }
    }

    /// JSON lines that contain `needle`, found by searching the raw bytes (session logs run to
    /// hundreds of MB; only a few thousand lines matter). Results are cached per file until it changes.
    private static func lines(_ url: URL, containing needle: String) -> [[String: Any]] {
        let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
        let stamp = "\((attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)|\(attrs?[.size] as? Int ?? 0)"
        if let hit = cache.get(url.path, stamp: stamp, needle: needle) { return hit }
        guard let data = try? Data(contentsOf: url, options: .alwaysMapped) else { return [] }
        let pattern = Data(needle.utf8)
        var out: [[String: Any]] = []
        var from = data.startIndex
        while from < data.endIndex, let r = data.range(of: pattern, in: from..<data.endIndex) {
            let start = data[data.startIndex..<r.lowerBound].lastIndex(of: 0x0A).map { $0 + 1 } ?? data.startIndex
            let end = data[r.upperBound..<data.endIndex].firstIndex(of: 0x0A) ?? data.endIndex
            if let obj = (try? JSONSerialization.jsonObject(with: data.subdata(in: start..<end))) as? [String: Any] {
                out.append(obj)
            }
            from = end
        }
        cache.set(url.path, stamp: stamp, needle: needle, lines: out)
        return out
    }

    private static let cache = LineCache()

    // MARK: Claude Code (~/.claude/projects/**/*.jsonl)

    /// $ per million tokens: input, output, cache read. Cache writes: 1.25× input (5 min), 2× (1 h).
    private static func price(_ model: String) -> (Double, Double, Double)? {
        let m = model.lowercased()
        switch true {
        case m.contains("fable"), m.contains("mythos"): return (10, 50, 0.25)
        case m.contains("opus-5-5"): return (4, 20, 0.20)
        case m.contains("opus-5"), m.contains("opus-4-8"), m.contains("opus-4-7"), m.contains("opus-4-6"),
             m.contains("opus-4-5"): return (5, 25, 0.50)
        case m.contains("opus"): return (15, 75, 1.50)
        case m.contains("sonnet-5"): return (2, 10, 0.20)
        case m.contains("sonnet"): return (3, 15, 0.30)
        case m.contains("haiku-4"): return (1, 5, 0.10)
        case m.contains("haiku"): return (0.8, 4, 0.08)
        default: return nil
        }
    }

    static func claude() -> ProviderUsage? {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let roots = [home.appendingPathComponent(".claude/projects"), home.appendingPathComponent(".config/claude/projects")]
            .filter { FileManager.default.fileExists(atPath: $0.path) }
        guard !roots.isEmpty else { return nil }
        let since = Calendar.current.date(byAdding: .day, value: -days, to: .now) ?? .distantPast
        var seen = Set<String>()
        var tokens = Array(repeating: 0, count: days + 1)
        var cost = Array(repeating: 0.0, count: days + 1)
        for url in roots.flatMap({ files(under: $0, since: since) }) {
            for entry in lines(url, containing: "\"usage\"") {
                guard let msg = entry["message"] as? [String: Any], let usage = msg["usage"] as? [String: Any],
                      let when = date(entry["timestamp"] as? String) else { continue }
                let key = "\(msg["id"] ?? "")|\(entry["requestId"] ?? "")"
                guard seen.insert(key).inserted else { continue }      // resumed sessions repeat messages
                let day = dayIndex(when)
                guard day <= days else { continue }
                let n = { (k: String) in usage[k] as? Int ?? 0 }
                let input = n("input_tokens"), output = n("output_tokens")
                let read = n("cache_read_input_tokens"), write = n("cache_creation_input_tokens")
                let split = usage["cache_creation"] as? [String: Any]
                let write1h = split?["ephemeral_1h_input_tokens"] as? Int ?? 0
                tokens[day] += input + output + read + write
                if let (pi, po, pr) = price(msg["model"] as? String ?? "") {
                    let w5 = Double(write - write1h), w1 = Double(write1h)
                    cost[day] += (Double(input) * pi + Double(output) * po + Double(read) * pr
                                  + w5 * pi * 1.25 + w1 * pi * 2) / 1_000_000
                }
            }
        }
        return ProviderUsage(id: "claude", name: "Claude", plan: nil, todayTokens: tokens[0],
                             monthTokens: tokens.reduce(0, +), todayCost: cost[0], monthCost: cost.reduce(0, +),
                             daily: Array(tokens.prefix(14).reversed()), note: "Claude Code on this Mac")
    }

    // MARK: Codex (~/.codex/sessions/YYYY/MM/DD/*.jsonl)

    static func codex() -> ProviderUsage? {
        let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".codex/sessions")
        guard FileManager.default.fileExists(atPath: root.path) else { return nil }
        let since = Calendar.current.date(byAdding: .day, value: -days, to: .now) ?? .distantPast
        var tokens = Array(repeating: 0, count: days + 1)
        var latest: (Date, [String: Any])?
        var plan: String?
        for url in files(under: root, since: since) {
            var previous = 0
            for entry in lines(url, containing: "token_count") {
                guard let payload = entry["payload"] as? [String: Any], payload["type"] as? String == "token_count",
                      let when = date(entry["timestamp"] as? String) else { continue }
                if let info = payload["info"] as? [String: Any],
                   let total = (info["total_token_usage"] as? [String: Any])?["total_tokens"] as? Int {
                    // totals are cumulative per session: count what each event added
                    let day = dayIndex(when)
                    if total > previous, day <= days { tokens[day] += total - previous }
                    previous = max(previous, total)
                }
                if let limits = payload["rate_limits"] as? [String: Any], latest == nil || when > latest!.0 {
                    latest = (when, limits)
                    plan = limits["plan_type"] as? String ?? plan
                }
            }
        }
        var limits: [UsageLimit] = []
        if let (asOf, l) = latest {
            for key in ["primary", "secondary"] {
                guard let w = l[key] as? [String: Any], let used = w["used_percent"] as? Double else { continue }
                let minutes = w["window_minutes"] as? Int ?? 0
                let name = minutes >= 10_000 ? "Weekly" : minutes >= 60 ? "\(minutes / 60)-hour" : "Session"
                let resets = (w["resets_at"] as? Double).map { Date(timeIntervalSince1970: $0) }
                limits.append(UsageLimit(name: name, used: used / 100, resets: resets, asOf: asOf))
            }
        }
        return ProviderUsage(id: "codex", name: "Codex", plan: plan?.capitalized, todayTokens: tokens[0],
                             monthTokens: tokens.reduce(0, +), daily: Array(tokens.prefix(14).reversed()),
                             limits: limits, note: "Codex CLI on this Mac")
    }

    // MARK: cloud (opt-in)

    /// Claude plan limits (5-hour, weekly) with Claude Code's own sign-in from the keychain.
    /// macOS asks you once to let Autm read it.
    // MARK: Cursor and Antigravity (VS Code forks: their state lives in a SQLite key-value table)

    private static func vscdb(_ app: String, _ key: String) -> String? {
        let db = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/\(app)/User/globalStorage/state.vscdb")
        guard FileManager.default.fileExists(atPath: db.path) else { return nil }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/sqlite3")
        p.arguments = ["-readonly", db.path, "select value from ItemTable where key = '\(key)'"]
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        p.waitUntilExit()
        let out = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return out.isEmpty ? nil : out
    }

    /// Cursor on this Mac: its plan, from its own state (no network).
    static func cursorLocal() -> ProviderUsage? {
        guard let plan = vscdb("Cursor", "cursorAuth/stripeMembershipType") else { return nil }
        var u = ProviderUsage(id: "cursor", name: "Cursor")
        u.plan = plan.capitalized
        u.note = "Plan from Cursor on this Mac; turn on cloud limits for requests used"
        return u
    }

    /// Cursor's monthly request limit, asked of cursor.com with Cursor's own saved sign-in.
    static func cursorCloud() async -> UsageLimit? {
        guard let token = vscdb("Cursor", "cursorAuth/accessToken") else { return nil }
        let parts = token.split(separator: ".")
        guard parts.count >= 2 else { return nil }
        var b64 = String(parts[1]).replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while b64.count % 4 != 0 { b64 += "=" }
        guard let payload = Data(base64Encoded: b64),
              let claims = try? JSONSerialization.jsonObject(with: payload) as? [String: Any],
              let sub = claims["sub"] as? String, let user = sub.split(separator: "|").last.map(String.init) else { return nil }
        var req = URLRequest(url: URL(string: "https://cursor.com/api/usage?user=\(user)")!)
        req.setValue("WorkosCursorSessionToken=\(user)%3A%3A\(token)", forHTTPHeaderField: "Cookie")
        req.timeoutInterval = 8
        guard let (data, resp) = try? await URLSession.shared.data(for: req), (resp as? HTTPURLResponse)?.statusCode == 200,
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        let models = json.values.compactMap { $0 as? [String: Any] }
        guard let main = models.first(where: { ($0["maxRequestUsage"] as? Int ?? 0) > 0 }),
              let used = main["numRequests"] as? Int, let max = main["maxRequestUsage"] as? Int else { return nil }
        let start = (json["startOfMonth"] as? String).flatMap { ISO8601DateFormatter().date(from: $0) }
        return UsageLimit(name: "Requests", used: min(1, Double(used) / Double(max)),
                          resets: start.flatMap { Calendar.current.date(byAdding: .month, value: 1, to: $0) }, asOf: .now)
    }

    /// Antigravity on this Mac (shown when installed; it keeps its quota to itself).
    static func antigravityLocal() -> ProviderUsage? {
        let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Antigravity")
        guard FileManager.default.fileExists(atPath: dir.path) else { return nil }
        var u = ProviderUsage(id: "antigravity", name: "Antigravity")
        u.note = "Antigravity doesn't share its quota with other apps yet"
        return u
    }

    static func claudeCloud() async -> (limits: [UsageLimit], plan: String?)? {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: "Claude Code-credentials",
                                    kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data,
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let oauth = json["claudeAiOauth"] as? [String: Any], let token = oauth["accessToken"] as? String
        else { return nil }
        var req = URLRequest(url: URL(string: "https://api.anthropic.com/api/oauth/usage")!)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("oauth-2025-04-20", forHTTPHeaderField: "anthropic-beta")
        req.timeoutInterval = 10
        guard let (body, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let usage = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { return nil }
        let names = ["five_hour": "5-hour", "seven_day": "Weekly", "seven_day_opus": "Weekly Opus",
                     "seven_day_sonnet": "Weekly Sonnet"]
        let limits = names.compactMap { key, name -> UsageLimit? in
            guard let w = usage[key] as? [String: Any], let u = (w["utilization"] as? Double) else { return nil }
            return UsageLimit(name: name, used: u / 100, resets: date(w["resets_at"] as? String), asOf: .now)
        }.sorted { $0.name < $1.name }
        return (limits, (oauth["subscriptionType"] as? String)?.capitalized)
    }

    /// Copilot quotas with the GitHub CLI's sign-in (`gh auth token`).
    static func copilotCloud() async -> ProviderUsage? {
        guard let gh = ["/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh"]
            .first(where: { FileManager.default.isExecutableFile(atPath: $0) }) else { return nil }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: gh)
        p.arguments = ["auth", "token"]
        let out = Pipe()
        p.standardOutput = out
        p.standardError = Pipe()
        guard (try? p.run()) != nil else { return nil }
        p.waitUntilExit()
        let token = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard p.terminationStatus == 0, !token.isEmpty else { return nil }
        var req = URLRequest(url: URL(string: "https://api.github.com/copilot_internal/user")!)
        req.setValue("token \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.timeoutInterval = 10
        guard let (body, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let json = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { return nil }
        let resets = (json["quota_reset_date"] as? String).flatMap { s -> Date? in
            let f = DateFormatter()
            f.dateFormat = "yyyy-MM-dd"
            return f.date(from: s)
        }
        let snapshots = json["quota_snapshots"] as? [String: Any] ?? [:]
        let limits = snapshots.compactMap { key, value -> UsageLimit? in
            guard let q = value as? [String: Any], q["unlimited"] as? Bool != true,
                  let left = q["percent_remaining"] as? Double else { return nil }
            let name = key == "premium_interactions" ? "Premium" : key.replacingOccurrences(of: "_", with: " ").capitalized
            return UsageLimit(name: name, used: 1 - left / 100, resets: resets, asOf: .now)
        }.sorted { $0.name < $1.name }
        return ProviderUsage(id: "copilot", name: "Copilot",
                             plan: (json["copilot_plan"] as? String)?.capitalized, limits: limits,
                             note: "GitHub, with your gh sign-in")
    }
}
