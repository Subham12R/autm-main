@preconcurrency import ApplicationServices
import AppKit

/// Swift's own last line of defence (spec 11). Python already asks before risky steps, but this
/// runs on every action regardless of what Python sends, so a backend bug can't slip a "Send"
/// through. Unless the action carries `confirmed` (which only BackendBridge sets, after you
/// approved it in the notch), it refuses:
///   - clicks / AX actions on elements whose label reads as risky (Send, Delete, Buy...),
///   - risky key combos (⌘↩ send, ⌘⌫ delete, ⇧⌘⌫ empty trash...),
///   - menu items whose path reads as risky,
///   - drags that drop onto something risky (the Trash, a Delete button),
///   - typing into a password field,
/// and refuses typing or keys when the app in front isn't the one the task was working in.
/// Word and key lists come from protocol/messages.schema.json (x-guardrails), shared with Python.
nonisolated enum SafetyGate {
    static func check(_ act: Act) throws {
        let args = act.args
        if case .bool(true)? = args["confirmed"] { return }

        switch act.action {
        case .click, .axAction:
            if let label = targetLabel(args), isRisky(label) {
                throw needsOK("“\(label.prefix(40))” needs your OK")
            }
        case .key:
            try requireSameApp(args)
            if let combo = args["combo"]?.text, isRiskyCombo(combo) {
                throw needsOK("\(combo) needs your OK")
            }
        case .type:
            try requireSameApp(args)
            if focusedIsSecure() {
                throw needsOK("typing into a password field needs your OK")
            }
        case .menu:
            if let path = menuPath(args), isRisky(path) {
                throw needsOK("“\(path)” needs your OK")
            }
        case .drag:
            if let label = targetLabel(args, prefix: "to_"), isRisky(label) {
                throw needsOK("dropping onto “\(label.prefix(40))” needs your OK")
            }
        case .scroll, .launchApp, .hover:
            break
        }
    }

    /// Prompt + detail for the approval shown in the notch.
    static func summary(_ act: Act) -> (prompt: String, detail: String?) {
        let args = act.args
        switch act.action {
        case .click, .axAction:
            let label = targetLabel(args).map { String($0.prefix(40)) }
            return (label.map { "Click “\($0)”?" } ?? "Allow this click?", appName(args))
        case .key:
            return ("Press \(args["combo"]?.text ?? "this key")?", appName(args))
        case .type:
            let text = args["text"]?.text ?? ""
            return ("Type into this field?", focusedIsSecure() ? "a password field" : String(text.prefix(60)))
        case .menu:
            return ("Choose “\(menuPath(args) ?? "this menu item")”?", appName(args))
        case .drag:
            let label = targetLabel(args, prefix: "to_").map { String($0.prefix(40)) }
            return (label.map { "Drop it on “\($0)”?" } ?? "Allow this drag?", appName(args))
        case .scroll, .launchApp, .hover:
            return ("Allow this \(act.action.rawValue.replacingOccurrences(of: "_", with: " "))?", nil)
        }
    }

    // MARK: checks

    private static let patterns: [NSRegularExpression] = Guardrails.riskWords.compactMap {
        try? NSRegularExpression(pattern: "\\b\(NSRegularExpression.escapedPattern(for: $0))\\b", options: .caseInsensitive)
    }

    static func isRisky(_ text: String) -> Bool {
        let range = NSRange(text.startIndex..., in: text)
        return patterns.contains { $0.firstMatch(in: text, range: range) != nil }
    }

    static func canonicalCombo(_ combo: String) -> String {
        let alias = ["command": "cmd", "⌘": "cmd", "option": "opt", "alt": "opt", "⌥": "opt", "control": "ctrl",
                     "⌃": "ctrl", "⇧": "shift", "backspace": "delete", "enter": "return"]
        let parts = combo.lowercased().replacingOccurrences(of: "-", with: "+").split(separator: "+")
            .map { alias[String($0).trimmingCharacters(in: .whitespaces)] ?? String($0).trimmingCharacters(in: .whitespaces) }
        let mods = ["ctrl", "cmd", "opt", "shift"].filter(parts.contains)
        let keys = parts.filter { !["ctrl", "cmd", "opt", "shift"].contains($0) }
        return (mods + keys).joined(separator: "+")
    }

    private static let riskyCombos: Set<String> = Set(Guardrails.riskyKeys.map(canonicalCombo))

    static func isRiskyCombo(_ combo: String) -> Bool {
        riskyCombos.contains(canonicalCombo(combo))
    }

    private static func requireSameApp(_ args: [String: JSONValue]) throws {
        guard let want = args["app"]?.text, want != "frontmost", !want.isEmpty else { return }
        let front = NSWorkspace.shared.frontmostApplication?.bundleIdentifier
        guard front == want else {
            throw Actions.Failure(code: .appChanged,
                                  message: "the app in front changed (\(front ?? "none") instead of \(want))")
        }
    }

    private static func focusedIsSecure() -> Bool {
        let system = AXUIElementCreateSystemWide()
        guard let focused = AXTree.copy(system, kAXFocusedUIElementAttribute) else { return false }
        let el = focused as! AXUIElement
        return (AXTree.copy(el, kAXSubroleAttribute) as? String) == kAXSecureTextFieldSubrole
    }

    // MARK: labels

    /// The label of the element an action targets: `node_id` or `x, y` (with `prefix: "to_"`, a drag's drop target).
    private static func targetLabel(_ args: [String: JSONValue], prefix: String = "") -> String? {
        if let id = args[prefix + "node_id"]?.text, let el = NodeRegistry.shared.element(id) {
            return label(of: el)
        }
        if let x = args[prefix + "x"]?.number, let y = args[prefix + "y"]?.number {
            var hit: AXUIElement?
            if AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(x), Float(y), &hit) == .success,
               let hit {
                return label(of: hit)
            }
        }
        return nil
    }

    /// Everything the element says about itself: title, description, linked label, help.
    static func label(of el: AXUIElement) -> String? {
        var parts: [String] = []
        for attr in [kAXTitleAttribute, kAXDescriptionAttribute, kAXHelpAttribute] {
            if let s = AXTree.copy(el, attr) as? String, !s.isEmpty { parts.append(s) }
        }
        if let t = AXTree.copy(el, kAXTitleUIElementAttribute) {
            let tl = t as! AXUIElement
            if let s = (AXTree.copy(tl, kAXValueAttribute) as? String) ?? (AXTree.copy(tl, kAXTitleAttribute) as? String),
               !s.isEmpty { parts.append(s) }
        }
        return parts.isEmpty ? nil : parts.joined(separator: " — ")
    }

    private static func menuPath(_ args: [String: JSONValue]) -> String? {
        switch args["path"] {
        case .string(let s): return s
        case .array(let list): return list.compactMap(\.text).joined(separator: " › ")
        default: return nil
        }
    }

    private static func appName(_ args: [String: JSONValue]) -> String? {
        guard let id = args["app"]?.text ?? args["bundle_id"]?.text, id != "frontmost",
              let app = NSRunningApplication.runningApplications(withBundleIdentifier: id).first else { return nil }
        return app.localizedName.map { "in \($0)" }
    }

    private static func needsOK(_ message: String) -> Actions.Failure {
        Actions.Failure(code: .needsConfirmation, message: message)
    }
}
