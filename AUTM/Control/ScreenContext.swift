import AppKit
import ApplicationServices

/// What is on screen right now, for screen-aware dictation: the app, the focused field, and the text
/// of the front window (an email thread, a chat) read through Accessibility. No screenshot here; if
/// the tree is thin the backend falls back to one. Password fields and password managers are never read.
nonisolated struct ScreenContext: Sendable {
    var app: String?
    var bundleID: String?
    var window: String?
    /// The focused field: what it's called and whether text can be typed into it.
    var field: String?
    var fieldIsText = false
    /// The focused field is a one-line box (To, Subject, search): a reply doesn't belong in it.
    var fieldIsSingleLine = false
    var pid: pid_t = 0
    var fieldText = ""
    /// Visible text, top to bottom, trimmed to a budget.
    var text = ""

    /// Names and terms on screen (people in the thread, product names), for the speech engine's
    /// vocabulary: capitalised words that aren't just starting a sentence, most frequent first.
    var names: [String] {
        let common: Set<String> = ["The", "This", "That", "And", "But", "For", "You", "Your", "Hi", "Hey", "Thanks", "Yes",
                                   "Today", "Yesterday", "Tomorrow", "Reply", "Forward", "Send", "Inbox", "Monday", "Tuesday",
                                   "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        var counts: [String: Int] = [:]
        var afterStop = true                                  // the first word of a sentence is capitalised anyway
        for token in text.split(whereSeparator: \.isWhitespace) {
            let word = token.trimmingCharacters(in: .punctuationCharacters)
            defer { afterStop = token.last.map { ".!?:\n".contains($0) } ?? false }
            guard !afterStop, word.count >= 3, word.first?.isUppercase == true, !common.contains(word),
                  word.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "'" || $0 == "-" }) else { continue }
            counts[word, default: 0] += 1
        }
        return counts.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }.prefix(30).map(\.key)
    }

    /// Thin when the tree gave us little to go on (web views that hide their text, canvases).
    var isThin: Bool { text.count < 120 }

    /// Apps whose contents are never read.
    static let neverRead: Set<String> = [
        "com.1password.1password", "com.agilebits.onepassword7", "com.apple.keychainaccess",
        "com.bitwarden.desktop", "com.lastpass.LastPass", "org.keepassxc.keepassxc", "com.apple.Passwords",
    ]
    static let notText: Set<String> = ["AXSlider", "AXScrollBar", "AXIncrementor", "AXValueIndicator", "AXProgressIndicator",
                                       "AXPopUpButton", "AXCheckBox", "AXRadioButton", "AXStepper", "AXSegmentedControl"]
    static let textRoles: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"]
    private static let readRoles: Set<String> = ["AXStaticText", "AXTextArea", "AXTextField", "AXHeading", "AXLink", "AXCell"]

    /// Reads the front app. AX calls block, so call this off the main actor.
    static func read(maxChars: Int = 6000, maxNodes: Int = 1500, seconds: Double = 1.0) -> ScreenContext? {
        // Electron and Chromium apps (Discord, Slack) publish their tree a moment after we ask for it: retry once
        guard let first = readOnce(maxChars: maxChars, maxNodes: maxNodes, seconds: seconds) else { return nil }
        guard first.text.isEmpty, !first.fieldIsText, first.bundleID.map({ !neverRead.contains($0) }) ?? true else { return first }
        usleep(600_000)
        return readOnce(maxChars: maxChars, maxNodes: maxNodes, seconds: seconds) ?? first
    }

    private static func readOnce(maxChars: Int, maxNodes: Int, seconds: Double) -> ScreenContext? {
        guard AXIsProcessTrusted(), let front = NSWorkspace.shared.frontmostApplication,
              front.processIdentifier != ProcessInfo.processInfo.processIdentifier else { return nil }
        var ctx = ScreenContext(app: front.localizedName, bundleID: front.bundleIdentifier)
        ctx.pid = front.processIdentifier
        if let id = front.bundleIdentifier, neverRead.contains(id) { return ctx }

        let root = AXUIElementCreateApplication(front.processIdentifier)
        AXUIElementSetMessagingTimeout(root, 0.5)
        Unlock.ensure(root, pid: front.processIdentifier)       // web views and Electron expose their tree on request

        if let f = AXTree.copy(root, kAXFocusedUIElementAttribute) {
            let el = f as! AXUIElement
            let a = AXTree.values(of: el)
            let role = a[kAXRoleAttribute] as? String ?? ""
            let secure = (a[kAXSubroleAttribute] as? String) == kAXSecureTextFieldSubrole
            ctx.fieldIsText = !secure && (textRoles.contains(role)
                                          || (isSettable(el) && a[kAXValueAttribute] is String && !notText.contains(role)))
            ctx.fieldIsSingleLine = ctx.fieldIsText && (role == "AXTextField" || role == "AXSearchField" || role == "AXComboBox")
            ctx.field = AXTree.label(a)
            if !secure, ctx.fieldIsText, let v = a[kAXValueAttribute] as? String { ctx.fieldText = String(v.suffix(1500)) }
        }
        let windowEl = AXTree.copy(root, kAXFocusedWindowAttribute).map { $0 as! AXUIElement }
        if let windowEl { ctx.window = AXTree.copy(windowEl, kAXTitleAttribute) as? String }

        var walker = Walker(limit: maxChars, nodes: maxNodes, deadline: Date().addingTimeInterval(seconds))
        walker.walk(windowEl ?? root, depth: 0, bucket: .other)
        // the open message / conversation first, then the rest of the window, then list panes (a mailbox's previews)
        let web = walker.take(.content, max: maxChars * 2 / 3, keepEnd: true)
        let other = walker.take(.other, max: maxChars - web.count)
        let list = walker.take(.list, max: max(0, min(1200, maxChars - web.count - other.count)))
        ctx.text = [web, other, list].filter { !$0.isEmpty }.joined(separator: "\n")
        return ctx
    }

    /// Moves the cursor from a one-line field (Mail opens a new message in To) to the message body: the biggest
    /// multi-line area in the front window. Returns true when it focused one.
    static func focusBody(pid: pid_t) -> Bool {
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.5)
        guard let w = AXTree.copy(root, kAXFocusedWindowAttribute) else { return false }
        var best: (area: Double, el: AXUIElement)?
        var budget = 600
        func visit(_ el: AXUIElement, _ depth: Int) {
            guard depth < 30, budget > 0 else { return }
            budget -= 1
            let role = AXTree.copy(el, kAXRoleAttribute) as? String ?? ""
            if role == "AXTextArea" || role == "AXWebArea" {
                let f = AXTree.frame(AXTree.values(of: el))
                if f.count == 4, f[2] * f[3] > (best?.area ?? 0) { best = (f[2] * f[3], el) }
                if role == "AXTextArea" { return }
            }
            for kid in (AXTree.copy(el, kAXChildrenAttribute) as? [AXUIElement]) ?? [] { visit(kid, depth + 1) }
        }
        visit(w as! AXUIElement, 0)
        guard let el = best?.el else { return false }
        return AXUIElementSetAttributeValue(el, kAXFocusedAttribute as CFString, kCFBooleanTrue) == .success
    }

    private static func isSettable(_ el: AXUIElement) -> Bool {
        var settable: DarwinBoolean = false
        return AXUIElementIsAttributeSettable(el, kAXValueAttribute as CFString, &settable) == .success && settable.boolValue
    }

    private enum Bucket { case content, other, list }

    /// Text we keep out of the budget: soft hyphens and zero-width padding that marketing emails stuff into previews.
    private static func clean(_ s: String) -> String {
        let junk = CharacterSet(charactersIn: "\u{00AD}\u{034F}\u{200B}\u{200C}\u{200D}\u{200E}\u{200F}\u{2060}\u{FEFF}")
        let t = String(String.UnicodeScalarView(s.unicodeScalars.filter { !junk.contains($0) }))
        return t.split(whereSeparator: { $0 == " " || $0 == "\u{00A0}" }).joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private struct Walker {
        let limit: Int
        var nodes: Int
        let deadline: Date
        private var buckets: [Bucket: [String]] = [:]
        private var seen = Set<String>()

        init(limit: Int, nodes: Int, deadline: Date) {
            self.limit = limit
            self.nodes = nodes
            self.deadline = deadline
        }

        /// `keepEnd`: when it doesn't fit, keep the start (who wrote, the subject) and most of the end, where a chat's
        /// latest messages sit next to the reply box (Discord puts its whole sidebar before them).
        func take(_ b: Bucket, max: Int, keepEnd: Bool = false) -> String {
            let all = buckets[b] ?? []
            if keepEnd, all.reduce(0, { $0 + $1.count + 1 }) > max {
                let head = Walker.fit(all, max / 4)
                let tail = Walker.fit(all.reversed(), max - max / 4 - 4).reversed()
                return (head + ["…"] + tail).joined(separator: "\n")
            }
            var out: [String] = []
            var n = 0
            for line in buckets[b] ?? [] where n < max {
                let piece = String(line.prefix(max - n))
                out.append(piece)
                n += piece.count + 1
            }
            return out.joined(separator: "\n")
        }

        private static func fit<S: Sequence>(_ lines: S, _ max: Int) -> [String] where S.Element == String {
            var out: [String] = []
            var n = 0
            for line in lines {
                guard n + line.count + 1 <= max else { break }
                out.append(line)
                n += line.count + 1
            }
            return out
        }

        mutating func walk(_ el: AXUIElement, depth: Int, bucket: Bucket) {
            guard depth < 40, nodes > 0, Date() < deadline else { return }
            nodes -= 1
            let a = AXTree.values(of: el)
            let role = a[kAXRoleAttribute] as? String ?? ""
            if (a[kAXSubroleAttribute] as? String) == kAXSecureTextFieldSubrole { return }
            var here = bucket
            if role == "AXWebArea" { here = .content }
            else if ["AXTable", "AXOutline", "AXList", "AXBrowser"].contains(role), bucket != .content { here = .list }
            if ScreenContext.readRoles.contains(role) {
                let own = (a[kAXValueAttribute] as? String)
                    ?? (a[kAXTitleAttribute] as? String) ?? (a[kAXDescriptionAttribute] as? String)
                if let own = own.map(ScreenContext.clean), own.count > 1, !seen.contains(own) {
                    seen.insert(own)
                    buckets[here, default: []].append(String(own.prefix(2000)))
                }
                if role == "AXTextArea" { return }              // its value already holds the children's text
            }
            let kids = (a[kAXChildrenAttribute] as? [AXUIElement]) ?? []
            if here == .list, bucket != .list {                  // a list pane must not eat the budget the open item needs
                let before = nodes
                nodes = min(nodes, 120)
                for kid in kids { walk(kid, depth: depth + 1, bucket: here) }
                nodes = before - (min(before, 120) - nodes)
            } else {
                for kid in kids { walk(kid, depth: depth + 1, bucket: here) }
            }
        }
    }
}
