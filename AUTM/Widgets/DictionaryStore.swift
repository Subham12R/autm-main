import Foundation
import Observation

/// The Terms, readable from the speech engines' threads.
nonisolated enum SpeechVocabulary {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var current: [String] = []
    static var terms: [String] { lock.withLock { current } }
    static func set(_ terms: [String]) { lock.withLock { current = terms } }
}

/// Your words, so Autm hears them right. Terms (names, jargon) are given to engines that take a
/// vocabulary; Corrections ("cloud code" -> "Claude Code") run after every transcription, whatever the
/// engine. Saved in `<data>/dictionary.json`.
@Observable
final class DictionaryStore {
    static let shared = DictionaryStore()

    struct Entry: Codable, Identifiable, Equatable {
        enum Kind: String, Codable { case term, correction }
        var id = UUID()
        var kind: Kind
        var text: String                 // the term, or what to write
        var heard: String = ""           // corrections: what the engine writes
        var matchCase = false            // terms: keep this exact capitalization
        var enabled = true
        var suggested: Bool?             // learned from a word you fixed after dictating: off until you add it
    }

    private(set) var entries: [Entry] = []
    @ObservationIgnored private let url: URL

    init(url: URL = AppFiles.url("dictionary.json")) {
        self.url = url
        if let data = try? Data(contentsOf: url), let saved = try? JSONDecoder().decode([Entry].self, from: data) {
            entries = saved
        }
        SpeechVocabulary.set(terms)
    }

    var terms: [String] { entries.filter { $0.kind == .term && $0.enabled }.map(\.text) }
    var suggestions: [Entry] { entries.filter { $0.suggested == true } }

    func addTerm(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !entries.contains(where: { $0.kind == .term && $0.text.lowercased() == t.lowercased() }) else { return }
        entries.insert(Entry(kind: .term, text: t, matchCase: t != t.lowercased()), at: 0)
        save()
    }

    func addCorrection(heard: String, write: String) {
        let h = heard.trimmingCharacters(in: .whitespacesAndNewlines), w = write.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !h.isEmpty, !w.isEmpty, h.lowercased() != w.lowercased(),
              !entries.contains(where: { $0.kind == .correction && $0.heard.lowercased() == h.lowercased() }) else { return }
        entries.insert(Entry(kind: .correction, text: w, heard: h), at: 0)
        save()
    }

    /// A correction learned from your edit, waiting for you in Settings › Dictionary (at most 20 wait).
    func suggest(heard: String, write: String) {
        let h = heard.lowercased()
        guard h != write.lowercased(), !entries.contains(where: { $0.kind == .correction && $0.heard.lowercased() == h }),
              !terms.contains(where: { $0.lowercased() == h }) else { return }
        entries.insert(Entry(kind: .correction, text: write, heard: heard, enabled: false, suggested: true), at: 0)
        let waiting = suggestions
        if waiting.count > 20, let oldest = waiting.last { entries.removeAll { $0.id == oldest.id } }
        save()
    }

    func accept(_ id: UUID) {
        guard let i = entries.firstIndex(where: { $0.id == id }) else { return }
        entries[i].enabled = true
        entries[i].suggested = nil
        save()
    }

    func update(_ e: Entry) {
        guard let i = entries.firstIndex(where: { $0.id == e.id }) else { return }
        entries[i] = e
        save()
    }

    func remove(_ id: UUID) {
        entries.removeAll { $0.id == id }
        save()
    }

    /// Apply corrections (whole words, any case), then give terms their exact capitalization.
    func correct(_ text: String) -> String {
        var out = text
        for e in entries where e.enabled && e.kind == .correction {
            out = Self.replace(e.heard, with: e.text, in: out)
        }
        for e in entries where e.enabled && e.kind == .term && e.matchCase {
            out = Self.replace(e.text, with: e.text, in: out)
        }
        return out
    }

    static func replace(_ phrase: String, with replacement: String, in text: String) -> String {
        let pattern = "(?<![\\p{L}\\p{N}])" + NSRegularExpression.escapedPattern(for: phrase) + "(?![\\p{L}\\p{N}])"
        guard let re = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else { return text }
        return re.stringByReplacingMatches(in: text, range: NSRange(text.startIndex..., in: text),
                                           withTemplate: NSRegularExpression.escapedTemplate(for: replacement))
    }

    private func save() {
        SpeechVocabulary.set(terms)
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(entries).write(to: url, options: .atomic)
    }
}

/// Short triggers that expand into longer text: say "insert my address", or let Autm type "my address"
/// anywhere it types. Saved in `<data>/snippets.json`.
@Observable
final class SnippetStore {
    static let shared = SnippetStore()

    struct Snippet: Codable, Identifiable, Equatable {
        var id = UUID()
        var trigger: String
        var text: String
        var enabled = true
    }

    private(set) var snippets: [Snippet] = []
    @ObservationIgnored private let url: URL

    init(url: URL = AppFiles.url("snippets.json")) {
        self.url = url
        if let data = try? Data(contentsOf: url), let saved = try? JSONDecoder().decode([Snippet].self, from: data) {
            snippets = saved
        }
    }

    func add(trigger: String, text: String) {
        let t = trigger.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !text.isEmpty else { return }
        snippets.removeAll { $0.trigger.lowercased() == t.lowercased() }
        snippets.insert(Snippet(trigger: t, text: text), at: 0)
        save()
    }

    func update(_ s: Snippet) {
        guard let i = snippets.firstIndex(where: { $0.id == s.id }) else { return }
        snippets[i] = s
        save()
    }

    func remove(_ id: UUID) {
        snippets.removeAll { $0.id == id }
        save()
    }

    /// "insert my address" / "paste my email" / "type the signature" -> that snippet.
    func spoken(_ text: String) -> Snippet? {
        let t = text.lowercased().trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
        for verb in ["insert ", "paste ", "type ", "write ", "put in "] where t.hasPrefix(verb) {
            var rest = String(t.dropFirst(verb.count))
            for article in ["my ", "the "] where rest.hasPrefix(article) && !match(rest) { rest = String(rest.dropFirst(article.count)) }
            if let s = snippets.first(where: { $0.enabled && $0.trigger.lowercased() == rest }) { return s }
        }
        return nil
    }

    private func match(_ trigger: String) -> Bool {
        snippets.contains { $0.enabled && $0.trigger.lowercased() == trigger }
    }

    /// Triggers inside text Autm is about to type, expanded (whole words, any case).
    func expand(_ text: String) -> String {
        var out = text
        for s in snippets where s.enabled {
            out = DictionaryStore.replace(s.trigger, with: s.text, in: out)
        }
        return out
    }

    /// macOS Text Replacements (System Settings › Keyboard › Text Replacements).
    func importTextReplacements() -> Int {
        let global = UserDefaults.standard.persistentDomain(forName: UserDefaults.globalDomain) ?? [:]
        let items = global["NSUserDictionaryReplacementItems"] as? [[String: Any]] ?? []
        var n = 0
        for item in items {
            guard let replace = item["replace"] as? String, let with = item["with"] as? String,
                  (item["on"] as? Int ?? 1) != 0 else { continue }
            add(trigger: replace, text: with)
            n += 1
        }
        return n
    }

    /// A JSON list of {trigger, text} (or {replace, with}), or CSV lines "trigger,text".
    func importFile(_ url: URL) -> Int {
        guard let data = try? Data(contentsOf: url) else { return 0 }
        var n = 0
        if let list = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] {
            for d in list {
                if let t = (d["trigger"] ?? d["replace"] ?? d["keyword"]) as? String,
                   let x = (d["text"] ?? d["with"] ?? d["snippet"]) as? String { add(trigger: t, text: x); n += 1 }
            }
        } else if let csv = String(data: data, encoding: .utf8) {
            for line in csv.split(whereSeparator: \.isNewline) {
                let parts = line.split(separator: ",", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces.union(CharacterSet(charactersIn: "\""))) }
                if parts.count == 2 { add(trigger: parts[0], text: parts[1]); n += 1 }
            }
        }
        return n
    }

    private func save() {
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(snippets).write(to: url, options: .atomic)
    }
}
