import Foundation

/// Matches "hey autm" plus the ways recognizers mishear it.
struct PhraseWakeDetector: WakeWordDetector {
    enum Sensitivity: String, CaseIterable {
        case strict      // the exact phrase only
        case balanced    // the phrase or a mishearing, allowing about a third of the letters to differ
        case lenient     // ...about half the letters
    }

    var sensitivity: Sensitivity = .balanced
    var lead = ["hey", "hi", "ok", "okay"]
    var name = "autm"
    /// How "autm" tends to come back from speech recognition.
    var aliases = ["autumn", "atom", "adam", "otto", "auto", "autom", "outum", "autem"]

    func match(in words: [String], window: Int = 8) -> Int? {
        guard words.count >= 2 else { return nil }
        let start = max(0, words.count - window)
        for i in stride(from: words.count - 2, through: start, by: -1) {
            if isLead(words[i]) && isName(words[i + 1]) { return i + 2 }
        }
        // recognizers sometimes fuse it: "heyautm"
        for i in stride(from: words.count - 1, through: start, by: -1) {
            if lead.contains(where: { words[i].hasPrefix($0) }) {
                let rest = lead.reduce(words[i]) { $0.hasPrefix($1) ? String($0.dropFirst($1.count)) : $0 }
                if !rest.isEmpty && isName(rest) { return i + 1 }
            }
        }
        return nil
    }

    private func isLead(_ w: String) -> Bool {
        sensitivity == .strict ? w == "hey" : lead.contains(w)
    }

    /// Live (fast) results stutter mid-word, e.g. "aututumn", so match by edit distance relative
    /// to length. Every real variant starts with "a" or "o"; requiring that keeps "hey tom" out.
    private func isName(_ w: String) -> Bool {
        if sensitivity == .strict { return w == name }
        guard let first = w.first, first == "a" || first == "o" else { return false }
        let divisor = sensitivity == .lenient ? 2 : 3
        return ([name] + aliases).contains { candidate in
            Self.distance(candidate, w) <= max(1, candidate.count / divisor)
        }
    }

    /// Levenshtein distance, small strings only.
    static func distance(_ a: String, _ b: String) -> Int {
        let a = Array(a), b = Array(b)
        if a.isEmpty { return b.count }
        if b.isEmpty { return a.count }
        var row = Array(0...b.count)
        for i in 1...a.count {
            var prev = row[0]
            row[0] = i
            for j in 1...b.count {
                let cur = row[j]
                row[j] = min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] == b[j - 1] ? 0 : 1))
                prev = cur
            }
        }
        return row[b.count]
    }
}
