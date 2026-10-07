import Foundation
import Observation

nonisolated struct CodingSession: Identifiable, Equatable, Sendable {
    enum Status: String, Sendable { case running = "Running", waiting = "Waiting", idle = "Idle" }

    let id: String
    let agent: String                 // "claude" | "codex"
    let project: String               // folder name
    let path: String
    var branch: String?
    var model: String?                // "Opus", "Sonnet", "GPT-5"...
    var surface: String               // "CLI", "VS Code", "Desktop"...
    var title: String                 // what the session is about
    var activity: String?             // "Editing CheckoutViewModel.swift"
    /// The last few steps, oldest first ("Read MediaPlayerView.swift"); the last one may be in progress.
    var steps: [String] = []
    var started: Date
    var updated: Date
    var messages = 0
    var tokens = 0
    var status: Status = .idle
}

/// AI coding sessions on this Mac, from the agents' own logs: Claude Code (~/.claude/projects) and
/// Codex (~/.codex/sessions), whether they run in a terminal, an IDE or a desktop app. A session
/// whose agent process is alive in that folder is Running (working) or Waiting (for you); the
/// rest of today's are Recent. Nothing is sent anywhere.
@Observable
final class CodingStore {
    private(set) var sessions: [CodingSession] = []
    private(set) var updated: Date?
    @ObservationIgnored private var watchers = 0
    @ObservationIgnored private var poller: Task<Void, Never>?

    var active: [CodingSession] { sessions.filter { $0.status != .idle } }
    var recent: [CodingSession] { sessions.filter { $0.status == .idle } }

    func watch() {
        watchers += 1
        guard poller == nil else { return }
        poller = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                try? await Task.sleep(for: .seconds(4))
            }
        }
    }

    func unwatch() {
        watchers = max(0, watchers - 1)
        if watchers == 0 { poller?.cancel(); poller = nil }
    }

    func refresh() async {
        let found = await Task.detached(priority: .utility) { CodingScan.all() }.value
        if found != sessions { sessions = found }
        updated = .now
    }

    var summary: String {
        let a = active
        guard !a.isEmpty else {
            return recent.isEmpty ? "No coding agents running" : "Nothing running now; \(recent.count) sessions earlier today"
        }
        let running = a.filter { $0.status == .running }.map(\.project)
        let waiting = a.filter { $0.status == .waiting }.map(\.project)
        var parts: [String] = []
        if !running.isEmpty { parts.append("working on \(running.joined(separator: ", "))") }
        if !waiting.isEmpty { parts.append("waiting for you in \(waiting.joined(separator: ", "))") }
        return "\(a.count) active: " + parts.joined(separator: "; ")
    }
}

nonisolated enum CodingScan {
    static let window: TimeInterval = 18 * 3600        // "today" for Recent

    static func all() -> [CodingSession] {
        let live = liveFolders()
        let found = claude(live: live["claude"] ?? []) + codex(live: live["codex"] ?? [])
        return found.sorted {
            let rank: (CodingSession.Status) -> Int = { $0 == .running ? 0 : $0 == .waiting ? 1 : 2 }
            return rank($0.status) != rank($1.status) ? rank($0.status) < rank($1.status) : $0.updated > $1.updated
        }
    }

    // MARK: live processes

    /// Working folders of running `claude` / `codex` processes (one `lsof` call).
    static func liveFolders() -> [String: Set<String>] {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof")
        p.arguments = ["-a", "-d", "cwd", "-c", "claude", "-c", "codex", "-Fcn"]
        let out = Pipe()
        p.standardOutput = out
        p.standardError = Pipe()
        guard (try? p.run()) != nil else { return [:] }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        var result: [String: Set<String>] = [:]
        var command = ""
        for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
            if line.hasPrefix("c") { command = String(line.dropFirst()).lowercased() }
            if line.hasPrefix("n") {
                let key = command.contains("codex") ? "codex" : "claude"
                result[key, default: []].insert(String(line.dropFirst()))
            }
        }
        return result
    }

    private static let iso: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    private static func date(_ s: Any?) -> Date? {
        guard let s = s as? String else { return nil }
        return iso.date(from: s) ?? ISO8601DateFormatter().date(from: s)
    }

    private static func recentFiles(_ root: URL, since: Date) -> [URL] {
        guard let e = FileManager.default.enumerator(at: root, includingPropertiesForKeys: [.contentModificationDateKey],
                                                     options: [.skipsHiddenFiles]) else { return [] }
        return e.compactMap { $0 as? URL }.filter {
            $0.pathExtension == "jsonl" && !$0.path.contains("/subagents/") &&
                ((try? $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast) >= since
        }
    }

    /// The last `bytes` of a log (sessions can be large; the state is at the end), plus its first lines.
    private static func entries(_ url: URL, tail bytes: Int = 1_500_000) -> (head: [[String: Any]], tail: [[String: Any]]) {
        guard let h = try? FileHandle(forReadingFrom: url) else { return ([], []) }
        defer { try? h.close() }
        let size = (try? h.seekToEnd()) ?? 0
        try? h.seek(toOffset: 0)
        let headData = (try? h.read(upToCount: 64_000)) ?? Data()
        try? h.seek(toOffset: size > UInt64(bytes) ? size - UInt64(bytes) : 0)
        let tailData = (try? h.readToEnd()) ?? Data()
        func parse(_ d: Data, dropFirst: Bool) -> [[String: Any]] {
            var lines = d.split(separator: 0x0A)
            if dropFirst, !lines.isEmpty { lines.removeFirst() }       // a partial line
            return lines.compactMap { (try? JSONSerialization.jsonObject(with: Data($0))) as? [String: Any] }
        }
        return (parse(headData, dropFirst: false).dropLast().map { $0 }, parse(tailData, dropFirst: size > UInt64(bytes)))
    }

    private static func short(model: String?) -> String? {
        guard let m = model?.lowercased() else { return nil }
        for name in ["fable", "mythos", "opus", "sonnet", "haiku"] where m.contains(name) { return name.capitalized }
        if m.hasPrefix("gpt") { return m.uppercased().replacingOccurrences(of: "GPT-", with: "GPT-") }
        return model
    }

    /// "Reading X" -> "Read X" (a step that's finished).
    private static func done(_ activity: String) -> String {
        for (now, past) in [("Reading", "Read"), ("Editing", "Edited"), ("Running", "Ran"), ("Searching", "Searched"),
                            ("Looking", "Looked")] where activity.hasPrefix(now) {
            return past + activity.dropFirst(now.count)
        }
        return activity
    }

    /// At most `n` characters, with an ellipsis when cut (a hard cut reads like a rendering bug).
    static func clip(_ s: String, _ n: Int) -> String {
        s.count <= n ? s : String(s.prefix(n - 1)).trimmingCharacters(in: .whitespaces) + "…"
    }

    private static func activity(tool: String, input: [String: Any]) -> String {
        let file = (input["file_path"] as? String ?? input["path"] as? String).map { ($0 as NSString).lastPathComponent }
        switch tool {
        case "Edit", "MultiEdit", "Write", "NotebookEdit": return "Editing \(file ?? "a file")"
        case "Read": return "Reading \(file ?? "a file")"
        case "Bash":
            // Claude Code says what each command is for; that reads better than the command
            if let d = (input["description"] as? String)?.trimmingCharacters(in: .whitespaces), !d.isEmpty {
                return Self.clip(d, 60)
            }
            let cmd = (input["command"] as? String ?? "a command")
                .replacingOccurrences(of: #"^cd\s+\S+\s*&&\s*"#, with: "", options: .regularExpression)
            return "Running " + Self.clip(cmd, 44)
        case "Grep", "Glob": return "Searching for " + Self.clip(input["pattern"] as? String ?? "code", 30)
        case "WebFetch", "WebSearch": return "Looking it up on the web"
        case "Task", "Agent": return "Running a sub-agent"
        default: return tool
        }
    }

    // MARK: Claude Code

    static func claude(live: Set<String>) -> [CodingSession] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let roots = [home.appendingPathComponent(".claude/projects"), home.appendingPathComponent(".config/claude/projects")]
        let since = Date.now.addingTimeInterval(-window)
        return roots.flatMap { recentFiles($0, since: since) }.compactMap { url -> CodingSession? in
            let (head, tail) = entries(url)
            let all = head + tail
            // the folder the session started in: the agent process stays there even when its
            // commands move around (cd backend && ...), so that's what matches the live process
            guard let cwd = all.lazy.compactMap({ $0["cwd"] as? String }).first else { return nil }
            var s = CodingSession(id: url.deletingPathExtension().lastPathComponent, agent: "claude",
                                  project: (cwd as NSString).lastPathComponent, path: cwd,
                                  surface: "CLI", title: "", started: .now, updated: .distantPast)
            s.started = head.lazy.compactMap { date($0["timestamp"]) }.first
                ?? (try? url.resourceValues(forKeys: [.creationDateKey]).creationDate) ?? .now
            var stop: String?
            var title: String?, prompt: String?
            for e in tail {
                if let t = date(e["timestamp"]) { s.updated = max(s.updated, t) }
                if let b = e["gitBranch"] as? String, !b.isEmpty, b != "HEAD" { s.branch = b }
                if let ep = e["entrypoint"] as? String { s.surface = surface(ep) }
                switch e["type"] as? String {
                case "ai-title": title = e["aiTitle"] as? String ?? title
                case "custom-title": title = e["customTitle"] as? String ?? e["title"] as? String ?? title
                case "last-prompt": prompt = e["lastPrompt"] as? String ?? prompt
                case "user":
                    if e["isMeta"] as? Bool != true { s.messages += 1 }
                case "assistant":
                    guard let m = e["message"] as? [String: Any] else { break }
                    s.messages += 1
                    s.model = short(model: m["model"] as? String) ?? s.model
                    stop = m["stop_reason"] as? String ?? stop
                    if let u = m["usage"] as? [String: Any] {
                        s.tokens += (u["input_tokens"] as? Int ?? 0) + (u["output_tokens"] as? Int ?? 0)
                            + (u["cache_creation_input_tokens"] as? Int ?? 0)
                    }
                    let uses = (m["content"] as? [[String: Any]])?.filter { $0["type"] as? String == "tool_use" } ?? []
                    for use in uses {
                        s.steps.append(done(activity(tool: use["name"] as? String ?? "", input: use["input"] as? [String: Any] ?? [:])))
                    }
                    if s.steps.count > 5 { s.steps.removeFirst(s.steps.count - 5) }
                    if let use = uses.last {
                        s.activity = activity(tool: use["name"] as? String ?? "", input: use["input"] as? [String: Any] ?? [:])
                    } else if stop == "end_turn" {
                        s.activity = nil
                    }
                default: break
                }
            }
            s.title = (title ?? prompt ?? "Untitled session").replacingOccurrences(of: "-", with: " ")
            let alive = live.contains(cwd)
            s.status = !alive ? .idle
                : (Date.now.timeIntervalSince(s.updated) < 45 || stop == "tool_use") ? .running : .waiting
            if s.status == .waiting { s.activity = nil }
            // one live process, several old logs in the same folder: only the newest is the live one
            return s
        }
        .reduce(into: [CodingSession]()) { out, s in
            if s.status != .idle, let i = out.firstIndex(where: { $0.path == s.path && $0.status != .idle }) {
                if s.updated > out[i].updated { var old = out[i]; old.status = .idle; old.activity = nil; out[i] = s; out.append(old) }
                else { var s = s; s.status = .idle; s.activity = nil; out.append(s) }
            } else {
                out.append(s)
            }
        }
    }

    private static func surface(_ entrypoint: String) -> String {
        let e = entrypoint.lowercased()
        if e.contains("vscode") { return "VS Code" }
        if e.contains("cursor") { return "Cursor" }
        if e.contains("jetbrains") { return "JetBrains" }
        if e.contains("desktop") { return "Desktop" }
        if e.contains("sdk") { return "SDK" }
        return "CLI"
    }

    // MARK: Codex

    static func codex(live: Set<String>) -> [CodingSession] {
        let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".codex/sessions")
        let since = Date.now.addingTimeInterval(-window)
        return recentFiles(root, since: since).compactMap { url -> CodingSession? in
            let (head, tail) = entries(url)
            guard let meta = head.first(where: { $0["type"] as? String == "session_meta" })?["payload"] as? [String: Any],
                  let cwd = meta["cwd"] as? String else { return nil }
            let source = (meta["originator"] as? String ?? meta["source"] as? String ?? "").lowercased()
            var s = CodingSession(id: url.deletingPathExtension().lastPathComponent, agent: "codex",
                                  project: (cwd as NSString).lastPathComponent, path: cwd,
                                  branch: (meta["git"] as? [String: Any])?["branch"] as? String,
                                  surface: source.contains("desktop") ? "Desktop" : source.contains("vscode") ? "VS Code" : "CLI",
                                  title: "", started: date(head.first?["timestamp"]) ?? .now, updated: .distantPast)
            var working = false
            for e in tail {
                if let t = date(e["timestamp"]) { s.updated = max(s.updated, t) }
                let p = e["payload"] as? [String: Any] ?? [:]
                switch (e["type"] as? String, p["type"] as? String) {
                case ("turn_context", _): s.model = short(model: p["model"] as? String) ?? s.model
                case ("event_msg", "task_started"): working = true
                case ("event_msg", "task_complete"): working = false; s.activity = nil
                case ("event_msg", "user_message"):
                    s.messages += 1
                    if let m = p["message"] as? String { s.title = Self.clip(m, 90) }
                case ("event_msg", "agent_message"):
                    s.messages += 1
                case ("event_msg", "token_count"):
                    if let total = ((p["info"] as? [String: Any])?["total_token_usage"] as? [String: Any])?["total_tokens"] as? Int {
                        s.tokens = max(s.tokens, total)
                    }
                case ("response_item", "function_call"), ("response_item", "custom_tool_call"):
                    s.activity = "Running " + (p["name"] as? String ?? "a tool")
                default: break
                }
            }
            if s.title.isEmpty { s.title = "Untitled session" }
            let alive = live.contains(cwd) || (source.contains("desktop") && Date.now.timeIntervalSince(s.updated) < 600)
            s.status = !alive ? .idle : (working || Date.now.timeIntervalSince(s.updated) < 45) ? .running : .waiting
            return s
        }
    }
}
