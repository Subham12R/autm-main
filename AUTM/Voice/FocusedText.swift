import ApplicationServices
import Foundation

/// The text field you're in, read over Accessibility: what's selected (dictating over a selection with an
/// instruction rewrites it) and what it says now (learning from the words you fix after dictating).
/// Secure fields are never read.
nonisolated enum FocusedText {
    static let maxSelection = 8000

    static func element() -> AXUIElement? {
        guard let v = copy(AXUIElementCreateSystemWide(), kAXFocusedUIElementAttribute),
              CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
        return (v as! AXUIElement)
    }

    static func isSecure(_ el: AXUIElement) -> Bool {
        (copy(el, kAXSubroleAttribute) as? String) == kAXSecureTextFieldSubrole
    }

    static func string(_ el: AXUIElement, _ attribute: String) -> String? {
        guard !isSecure(el) else { return nil }
        return copy(el, attribute) as? String
    }

    /// The selected text in the focused field, when there is some (and it isn't a whole document).
    static func selection() -> String? {
        guard let el = element(), let s = string(el, kAXSelectedTextAttribute) else { return nil }
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty || t.count > maxSelection ? nil : s
    }

    private static func copy(_ el: AXUIElement, _ attribute: String) -> CFTypeRef? {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(el, attribute as CFString, &value) == .success ? value : nil
    }
}

/// Dictionary layer, learned: a few seconds after a dictation is typed, the field is read again; a word you
/// re-spelled in it ("Kustab" -> "Kustav") becomes a suggested correction in Settings › Dictionary, used
/// only once you add it.
enum EditLearner {
    static let delay: Duration = .seconds(8)

    @MainActor static func watch(_ inserted: String) {
        guard let field = FocusedText.element(), !FocusedText.isSecure(field) else { return }
        Task { @MainActor in
            try? await Task.sleep(for: delay)
            guard let now = FocusedText.string(field, kAXValueAttribute) else { return }
            for f in fixes(inserted: inserted, now: now) {
                DictionaryStore.shared.suggest(heard: f.heard, write: f.write)
                FileLog.write("dictation", "learned a suggestion from your edit")
            }
        }
    }

    /// Words of `inserted` you changed in `now`: the stretch of `now` that matches it best, with one or two
    /// words different, each a re-spelling (close letters) rather than a different word.
    nonisolated static func fixes(inserted: String, now: String) -> [(heard: String, write: String)] {
        let a = Array(words(inserted).prefix(120)), b = Array(words(now).suffix(5000))
        guard a.count >= 3, b.count >= a.count else { return [] }
        let la = a.map { $0.lowercased() }, lb = b.map { $0.lowercased() }
        var best = (start: -1, same: -1)
        for s in 0...(b.count - a.count) {
            var same = 0
            for i in 0..<a.count where la[i] == lb[s + i] { same += 1 }
            if same > best.same { best = (s, same) }
        }
        let changed = a.count - best.same
        guard best.start >= 0, changed >= 1, changed <= 2 else { return [] }
        var out: [(heard: String, write: String)] = []
        for i in 0..<a.count where la[i] != lb[best.start + i] {
            let h = a[i], w = b[best.start + i]
            guard h.count >= 3, w.count >= 3, h.allSatisfy(\.isLetter), w.allSatisfy(\.isLetter),
                  distance(la[i], lb[best.start + i]) <= max(2, w.count / 3) else { continue }
            out.append((h, w))
        }
        return out
    }

    nonisolated static func words(_ s: String) -> [String] {
        s.split(whereSeparator: { !($0.isLetter || $0.isNumber || $0 == "'") }).map(String.init)
    }

    /// Levenshtein distance.
    nonisolated static func distance(_ a: String, _ b: String) -> Int {
        let a = Array(a), b = Array(b)
        guard !a.isEmpty else { return b.count }
        guard !b.isEmpty else { return a.count }
        var row = Array(0...b.count)
        for i in 1...a.count {
            var prev = row[0]
            row[0] = i
            for j in 1...b.count {
                let cur = row[j]
                row[j] = a[i - 1] == b[j - 1] ? prev : min(prev, row[j], row[j - 1]) + 1
                prev = cur
            }
        }
        return row[b.count]
    }
}
