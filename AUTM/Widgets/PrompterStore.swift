import Foundation
import Observation

/// Teleprompter: the script, where you are in it, and how it moves. Follows your voice when it
/// can (on-device speech, nothing recorded); otherwise scrolls at a steady words-per-minute.
@Observable
final class PrompterStore {
    enum Mode: Equatable { case idle, running, paused }

    /// One spoken line: a sentence (or a short clause of a long one). The view lays these out.
    struct Line: Identifiable, Equatable {
        let id: Int
        let words: [String]            // as written
        let first: Int                 // index of its first word in the script
        let paragraphStart: Bool
    }

    private(set) var script = ""
    private(set) var lines: [Line] = []
    /// Normalized words ("don't" -> "dont"), for following your voice.
    @ObservationIgnored private(set) var keys: [String] = []

    /// Words read so far (fractional while scrolling steadily).
    private(set) var position: Double = 0
    private(set) var mode: Mode = .idle
    // clamp only when out of range: with @Observable, assigning inside didSet runs didSet again
    var wpm: Double = 140 {
        didSet {
            if wpm != min(260, max(60, wpm)) { wpm = min(260, max(60, wpm)); return }
            rebase()
            saveSettings()
        }
    }
    var fontSize: Double = 26 {
        didSet {
            if fontSize != min(40, max(18, fontSize)) { fontSize = min(40, max(18, fontSize)); return }
            saveSettings()
        }
    }
    var followVoice = true { didSet { rebase(); saveSettings(); onListening?(listening) } }
    var editing = false
    /// Autm is writing a script (Gemma on this Mac).
    var writing = false
    /// Your voice was heard in the last few seconds (the mic dot).
    private(set) var hearing = false
    /// Mic unavailable: steady speed instead.
    private(set) var voiceUnavailable = false

    /// Mic on/off for the voice listener (the app pauses the wake word meanwhile).
    @ObservationIgnored var onListening: ((Bool) -> Void)?
    @ObservationIgnored private var steadyFrom: (date: Date, position: Double)?
    @ObservationIgnored private var hearingTask: Task<Void, Never>?

    var wordCount: Int { keys.count }
    var isEmpty: Bool { keys.isEmpty }
    var listening: Bool { mode == .running && followVoice && !voiceUnavailable }
    var steady: Bool { mode == .running && !listening }
    var finished: Bool { !isEmpty && position >= Double(wordCount) }
    var minutes: Double { Double(wordCount) / wpm }

    init() {
        let d = UserDefaults.standard
        if d.object(forKey: "prompter.wpm") != nil { wpm = d.double(forKey: "prompter.wpm") }
        if d.object(forKey: "prompter.font") != nil { fontSize = d.double(forKey: "prompter.font") }
        if d.object(forKey: "prompter.follow") != nil { followVoice = d.bool(forKey: "prompter.follow") }
        if let saved = try? String(contentsOf: Self.file, encoding: .utf8) { setScript(saved, save: false) }
    }

    // MARK: script

    func load(_ text: String) {
        setScript(text, save: true)
        mode = .idle
        editing = false
        writing = false
        onListening?(false)
    }

    private func setScript(_ text: String, save: Bool) {
        script = text.trimmingCharacters(in: .whitespacesAndNewlines)
        (lines, keys) = Self.layout(script)
        position = 0
        steadyFrom = nil
        if save && script.isEmpty {
            try? FileManager.default.removeItem(at: Self.file)                // cleared: not back on the next launch
        } else if save {
            try? FileManager.default.createDirectory(at: Self.file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try? script.write(to: Self.file, atomically: true, encoding: .utf8)
        }
    }

    // MARK: control

    func start() {
        guard !isEmpty else { return }
        if finished { position = 0 }
        editing = false
        mode = .running
        rebase()
        onListening?(listening)
    }

    func pause() {
        guard mode == .running else { return }
        position = currentPosition()
        steadyFrom = nil
        mode = .paused
        onListening?(false)
    }

    func toggle() { mode == .running ? pause() : start() }

    func restart() {
        position = 0
        rebase()
    }

    func stop() {
        pause()
        mode = .idle
        position = 0
    }

    /// "faster", "slower" or a number of words a minute.
    func speed(_ value: String?) {
        switch value?.lowercased() {
        case "faster": wpm += 20
        case "slower": wpm -= 20
        case let v?: if let n = Double(v) { wpm = n }
        default: break
        }
    }

    /// Jump to a line (tap a line to start from there).
    func jump(to line: Line) {
        position = Double(line.first)
        rebase()
    }

    /// Where the reading is right now: steady mode moves with the clock.
    func currentPosition(at now: Date = .now) -> Double {
        guard steady, let from = steadyFrom else { return position }
        return min(Double(wordCount), from.position + now.timeIntervalSince(from.date) * wpm / 60)
    }

    private func rebase() {
        position = currentPosition()
        steadyFrom = steady ? (.now, position) : nil
    }

    func micFailed() {
        voiceUnavailable = true
        rebase()
    }

    // MARK: following your voice

    /// A new running transcript from the recognizer: find where its last words are in the script,
    /// just ahead of where you are, and move there. Never moves back; ad-libs simply don't match.
    func heard(_ transcript: String) {
        guard listening else { return }
        let said = Self.normalize(transcript).suffix(7).map { $0 }
        guard said.count >= 2 else { return }
        markHearing()
        let here = Int(position)
        let lo = max(0, here - 4), hi = min(keys.count - 1, here + 45)
        guard lo <= hi else { return }
        var best: (end: Int, score: Int)?
        for end in lo...hi {
            let start = max(0, end - said.count - 2)
            let score = Self.overlap(said, Array(keys[start...end]), lastMustMatch: true)
            if score > (best?.score ?? 0) { best = (end, score) }
        }
        let needed = min(3, said.count)
        guard let best, best.score >= needed, Double(best.end + 1) > position else { return }
        position = Double(best.end + 1)
    }

    private func markHearing() {
        hearing = true
        hearingTask?.cancel()
        hearingTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(2))
            if !Task.isCancelled { self?.hearing = false }
        }
    }

    /// In-order matches between what was said and a stretch of the script (fuzzy per word).
    static func overlap(_ said: [String], _ script: [String], lastMustMatch: Bool) -> Int {
        guard let last = script.last, !said.isEmpty else { return 0 }
        if lastMustMatch, !said.suffix(2).contains(where: { same($0, last) }) { return 0 }
        var dp = Array(repeating: Array(repeating: 0, count: script.count + 1), count: said.count + 1)
        for i in 1...said.count {
            for j in 1...max(1, script.count) where j <= script.count {
                dp[i][j] = same(said[i - 1], script[j - 1]) ? dp[i - 1][j - 1] + 1 : max(dp[i - 1][j], dp[i][j - 1])
            }
        }
        return dp[said.count][script.count]
    }

    static func same(_ a: String, _ b: String) -> Bool {
        if a == b { return true }
        guard a.count >= 4, b.count >= 4 else { return false }
        return a.hasPrefix(b) || b.hasPrefix(a) || PhraseWakeDetector.distance(a, b) <= 1
    }

    static func normalize(_ text: String) -> [String] {
        text.lowercased()
            .replacingOccurrences(of: "’", with: "'")
            .split { !$0.isLetter && !$0.isNumber && $0 != "'" }
            .map { $0.replacingOccurrences(of: "'", with: "") }
            .filter { !$0.isEmpty }
    }

    // MARK: layout

    /// Sentences as lines; very long sentences split at a comma near the middle.
    static func layout(_ script: String) -> ([Line], [String]) {
        var lines: [Line] = []
        var keys: [String] = []
        let paragraphs = script.components(separatedBy: .newlines).map { $0.trimmingCharacters(in: .whitespaces) }
        var newParagraph = true
        for p in paragraphs {
            if p.isEmpty { newParagraph = true; continue }
            for sentence in sentences(p) {
                for chunk in split(sentence) {
                    let words = chunk.split(separator: " ").map(String.init)
                    guard !words.isEmpty else { continue }
                    lines.append(Line(id: lines.count, words: words, first: keys.count, paragraphStart: newParagraph))
                    newParagraph = false
                    for w in words { keys.append(normalize(w).joined()) }
                }
            }
        }
        return (lines, keys)
    }

    private static func sentences(_ text: String) -> [String] {
        var out: [String] = []
        text.enumerateSubstrings(in: text.startIndex..., options: .bySentences) { s, _, _, _ in
            if let s = s?.trimmingCharacters(in: .whitespaces), !s.isEmpty { out.append(s) }
        }
        return out.isEmpty ? [text] : out
    }

    private static func split(_ sentence: String) -> [String] {
        let words = sentence.split(separator: " ")
        guard words.count > 16 else { return [sentence] }
        let mid = words.count / 2
        let cut = (0..<words.count).filter { words[$0].hasSuffix(",") || words[$0].hasSuffix(";") || words[$0].hasSuffix("—") }
            .min { abs($0 - mid) < abs($1 - mid) }
        let at = cut.map { $0 + 1 } ?? mid
        guard at > 3, at < words.count - 3 else { return [sentence] }
        return [words[..<at].joined(separator: " "), words[at...].joined(separator: " ")]
    }

    #if DEBUG
    /// Snapshots: show a script mid-read without saving it, touching settings or the mic.
    func preview(_ text: String, position: Double, running: Bool) {
        setScript(text, save: false)
        self.position = position
        mode = running ? .running : .paused
        voiceUnavailable = false
    }
    #endif

    // MARK: persistence

    private static var file: URL { AppFiles.url("prompter.txt") }

    private func saveSettings() {
        let d = UserDefaults.standard
        d.set(wpm, forKey: "prompter.wpm")
        d.set(fontSize, forKey: "prompter.font")
        d.set(followVoice, forKey: "prompter.follow")
    }

    var summary: String {
        isEmpty ? "No script yet. Ask me to write one, or paste yours"
            : "\(wordCount) words, about \(max(1, Int(minutes.rounded()))) min at \(Int(wpm)) words a minute"
    }
}
