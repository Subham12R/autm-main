import AppKit
import Observation

/// Dictation mode: hold (or press) its own shortcut, talk, and what you said is typed where your
/// cursor is. It never goes to Autm as a request. Settings › Dictation.
@Observable
final class DictationSettings {
    static let shared = DictationSettings()

    enum Mode: String, CaseIterable { case hold = "Hold", toggle = "Toggle" }
    enum Insert: String, CaseIterable { case paste = "Paste", type = "Type" }
    enum Style: String, CaseIterable { case notch = "Notch", overlay = "Overlay", indicator = "Indicator" }
    enum Theme: String, CaseIterable { case classic = "Classic", glass = "Glass", light = "Light" }
    enum Visibility: String, CaseIterable { case dictating = "While dictating", always = "Always" }
    enum Display: String, CaseIterable { case active = "Active screen", main = "Main screen" }
    enum Position: String, CaseIterable { case top = "Top", bottom = "Bottom" }
    enum RightSide: String, CaseIterable { case waveform = "Waveform", timer = "Timer" }
    enum Size: String, CaseIterable { case compact = "Compact", regular = "Regular" }

    var enabled: Bool { didSet { save("enabled", enabled) } }
    var mode: Mode { didSet { save("mode", mode.rawValue) } }
    var insert: Insert { didSet { save("insert", insert.rawValue) } }
    var removeFillers: Bool { didSet { save("removeFillers", removeFillers) } }
    var mindCleanup: Bool { didSet { save("mindCleanup", mindCleanup) } }
    /// Text selected + an instruction ("make this more formal"): the selection is rewritten instead of typed over.
    var commands: Bool { didSet { save("commands", commands) } }
    /// A word you re-spell right after dictating becomes a suggested Dictionary correction.
    var learnEdits: Bool { didSet { save("learnEdits", learnEdits) } }
    /// The backend's cleanup level (voice/pipeline.py): off, plain (no model) or smart (with Qwen).
    var cleanup: String { mindCleanup ? "smart" : removeFillers ? "plain" : "off" }
    /// Read the screen while you dictate: names on it fix spelling, and "reply to this" drafts a reply from it.
    var screenAware: Bool { didSet { save("screenAware", screenAware) } }
    var style: Style { didSet { save("style", style.rawValue) } }
    var theme: Theme { didSet { save("theme", theme.rawValue) } }
    var visibility: Visibility { didSet { save("visibility", visibility.rawValue) } }
    var display: Display { didSet { save("display", display.rawValue) } }
    var position: Position { didSet { save("position", position.rawValue) } }
    var rightSide: RightSide { didSet { save("rightSide", rightSide.rawValue) } }
    var size: Size { didSet { save("size", size.rawValue) } }
    /// Days of history kept: 0 = none, -1 = forever.
    var historyDays: Int { didSet { save("historyDays", historyDays); DictationHistory.shared.prune() } }
    /// Settings › Dictation is the page shown, and the Settings window is in front: the indicator
    /// shows as a live preview. (The window is kept when closed, so the page alone isn't enough.)
    var previewing = false
    var settingsFront = false
    var showsPreview: Bool { previewing && settingsFront }

    @ObservationIgnored var onChange: (() -> Void)?

    private init() {
        let d = UserDefaults.standard
        func pick<T: RawRepresentable>(_ key: String, _ fallback: T) -> T where T.RawValue == String {
            d.string(forKey: "dictation." + key).flatMap(T.init(rawValue:)) ?? fallback
        }
        enabled = d.object(forKey: "dictation.enabled") as? Bool ?? true
        mode = pick("mode", Mode.hold)
        insert = pick("insert", Insert.paste)
        removeFillers = d.object(forKey: "dictation.removeFillers") as? Bool ?? true
        mindCleanup = d.bool(forKey: "dictation.mindCleanup")
        commands = d.object(forKey: "dictation.commands") as? Bool ?? true
        learnEdits = d.object(forKey: "dictation.learnEdits") as? Bool ?? true
        screenAware = d.object(forKey: "dictation.screenAware") as? Bool ?? true
        style = pick("style", Style.overlay)
        theme = pick("theme", Theme.classic)
        visibility = pick("visibility", Visibility.dictating)
        display = pick("display", Display.active)
        position = pick("position", Position.bottom)
        rightSide = pick("rightSide", RightSide.waveform)
        size = pick("size", Size.compact)
        historyDays = d.object(forKey: "dictation.historyDays") as? Int ?? 7
    }

    private func save(_ key: String, _ value: Any) {
        UserDefaults.standard.set(value, forKey: "dictation." + key)
        onChange?()
    }
}

/// What you dictated, newest first, in `<data>/dictation.jsonl` on this Mac only.
@Observable
final class DictationHistory {
    static let shared = DictationHistory()

    struct Entry: Codable, Identifiable, Equatable {
        var id = UUID()
        let text: String
        let raw: String
        let app: String?
        let date: Date
        let seconds: Double
    }

    private(set) var entries: [Entry] = []
    private static var file: URL { AppFiles.url("dictation.jsonl") }

    private init() {
        let dec = JSONDecoder()
        let lines = (try? String(contentsOf: Self.file, encoding: .utf8))?.split(separator: "\n") ?? []
        entries = lines.compactMap { try? dec.decode(Entry.self, from: Data($0.utf8)) }.reversed()
        prune()
    }

    func add(_ e: Entry) {
        guard DictationSettings.shared.historyDays != 0 else { return }
        entries.insert(e, at: 0)
        prune()
    }

    func delete(_ id: Entry.ID) {
        entries.removeAll { $0.id == id }
        write()
    }

    func clear() {
        entries = []
        write()
    }

    /// Drops what's older than the retention you picked, and rewrites the file.
    func prune() {
        let days = DictationSettings.shared.historyDays
        if days == 0 { entries = [] }
        else if days > 0 { entries.removeAll { $0.date < Date.now.addingTimeInterval(-Double(days) * 86_400) } }
        if entries.count > 500 { entries.removeLast(entries.count - 500) }
        write()
    }

    private func write() {
        let enc = JSONEncoder()
        let body = entries.reversed().compactMap { try? enc.encode($0) }.compactMap { String(data: $0, encoding: .utf8) }
            .joined(separator: "\n")
        if body.isEmpty {
            try? FileManager.default.removeItem(at: Self.file)
        } else {
            try? FileManager.default.createDirectory(at: Self.file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try? (body + "\n").write(to: Self.file, atomically: true, encoding: .utf8)
            try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: Self.file.path)
        }
    }
}

/// The live state the indicator draws (separate from the notch's).
@Observable
final class DictationLive {
    static let shared = DictationLive()
    enum Phase { case idle, listening, finishing }
    var phase: Phase = .idle
    var level: Double = 0 {
        didSet {                                          // the waveform: the last couple of seconds
            levels.append(level)
            if levels.count > 28 { levels.removeFirst(levels.count - 28) }
        }
    }
    private(set) var levels: [Double] = Array(repeating: 0, count: 28)
    var started = Date()
    var text = ""
}

enum Dictation {
    /// Plain cleanup when the backend doesn't answer: fillers and stutters out, a capital, an end mark (the
    /// backend's `pipeline.tidy` does much more: corrections, spoken punctuation, addresses, lists, app style).
    static func tidy(_ text: String) -> String {
        var t = text.replacingOccurrences(of: #"(?i)(^|(?<=[\s,.;!?]))(um+|uh+|uhm+|erm*|ah+|hmm+|mhm)[,.]?(?=\s|$)"#,
                                          with: "", options: .regularExpression)
        t = t.replacingOccurrences(of: #"(?i)\b(\w+)(\s+\1\b)+"#, with: "$1", options: .regularExpression)
        t = t.replacingOccurrences(of: #"\s+([,.;!?])"#, with: "$1", options: .regularExpression)
        t = t.replacingOccurrences(of: #"\s{2,}"#, with: " ", options: .regularExpression)
            .trimmingCharacters(in: CharacterSet(charactersIn: " ,"))
        guard let first = t.first else { return "" }
        t = first.uppercased() + t.dropFirst()
        if let last = t.last, last.isLetter || last.isNumber {
            let questions: Set<String> = ["what", "why", "how", "when", "where", "who", "which", "whose", "is", "are",
                                          "am", "can", "could", "do", "does", "did", "will", "would", "should",
                                          "shall", "may", "have", "has"]
            let head = t.split(separator: " ").first.map { $0.lowercased().trimmingCharacters(in: .punctuationCharacters) } ?? ""
            t += questions.contains(head) ? "?" : "."
        }
        return t
    }
}
