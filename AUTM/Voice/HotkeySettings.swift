import AppKit
import Carbon.HIToolbox
import Observation

/// One key combination: a virtual key code and Carbon modifier flags.
struct KeyCombo: Equatable, Codable {
    var keyCode: UInt32
    var modifiers: UInt32

    /// "⌥ Space", "⌥ ⇧ Esc" as key caps.
    var caps: [String] {
        var out: [String] = []
        if modifiers & UInt32(controlKey) != 0 { out.append("⌃") }
        if modifiers & UInt32(optionKey) != 0 { out.append("⌥") }
        if modifiers & UInt32(shiftKey) != 0 { out.append("⇧") }
        if modifiers & UInt32(cmdKey) != 0 { out.append("⌘") }
        out.append(Self.keyName(keyCode))
        return out
    }

    var text: String { caps.joined() }

    /// AppKit's flags -> Carbon's, for registering.
    static func carbon(_ flags: NSEvent.ModifierFlags) -> UInt32 {
        var m: UInt32 = 0
        if flags.contains(.control) { m |= UInt32(controlKey) }
        if flags.contains(.option) { m |= UInt32(optionKey) }
        if flags.contains(.shift) { m |= UInt32(shiftKey) }
        if flags.contains(.command) { m |= UInt32(cmdKey) }
        return m
    }

    static func keyName(_ code: UInt32) -> String {
        let named: [Int: String] = [
            kVK_Space: "Space", kVK_Escape: "Esc", kVK_Return: "Return", kVK_Tab: "Tab", kVK_Delete: "Delete",
            kVK_ForwardDelete: "⌦", kVK_LeftArrow: "←", kVK_RightArrow: "→", kVK_UpArrow: "↑", kVK_DownArrow: "↓",
            kVK_Home: "Home", kVK_End: "End", kVK_PageUp: "PgUp", kVK_PageDown: "PgDn",
            kVK_F1: "F1", kVK_F2: "F2", kVK_F3: "F3", kVK_F4: "F4", kVK_F5: "F5", kVK_F6: "F6", kVK_F7: "F7",
            kVK_F8: "F8", kVK_F9: "F9", kVK_F10: "F10", kVK_F11: "F11", kVK_F12: "F12", kVK_F13: "F13",
            kVK_F14: "F14", kVK_F15: "F15", kVK_F16: "F16", kVK_F17: "F17", kVK_F18: "F18", kVK_F19: "F19",
            kVK_ANSI_Grave: "`", kVK_ANSI_Minus: "-", kVK_ANSI_Equal: "=", kVK_ANSI_LeftBracket: "[",
            kVK_ANSI_RightBracket: "]", kVK_ANSI_Backslash: "\\", kVK_ANSI_Semicolon: ";", kVK_ANSI_Quote: "'",
            kVK_ANSI_Comma: ",", kVK_ANSI_Period: ".", kVK_ANSI_Slash: "/",
        ]
        if let n = named[Int(code)] { return n }
        let letters: [Int: String] = [
            kVK_ANSI_A: "A", kVK_ANSI_B: "B", kVK_ANSI_C: "C", kVK_ANSI_D: "D", kVK_ANSI_E: "E", kVK_ANSI_F: "F",
            kVK_ANSI_G: "G", kVK_ANSI_H: "H", kVK_ANSI_I: "I", kVK_ANSI_J: "J", kVK_ANSI_K: "K", kVK_ANSI_L: "L",
            kVK_ANSI_M: "M", kVK_ANSI_N: "N", kVK_ANSI_O: "O", kVK_ANSI_P: "P", kVK_ANSI_Q: "Q", kVK_ANSI_R: "R",
            kVK_ANSI_S: "S", kVK_ANSI_T: "T", kVK_ANSI_U: "U", kVK_ANSI_V: "V", kVK_ANSI_W: "W", kVK_ANSI_X: "X",
            kVK_ANSI_Y: "Y", kVK_ANSI_Z: "Z", kVK_ANSI_0: "0", kVK_ANSI_1: "1", kVK_ANSI_2: "2", kVK_ANSI_3: "3",
            kVK_ANSI_4: "4", kVK_ANSI_5: "5", kVK_ANSI_6: "6", kVK_ANSI_7: "7", kVK_ANSI_8: "8", kVK_ANSI_9: "9",
        ]
        return letters[Int(code)] ?? "Key \(code)"
    }
}

/// What each shortcut does. Talk is held (press to listen, release to send); the rest fire on press.
enum ShortcutAction: String, CaseIterable, Identifiable {
    case talk, dictate, stop, stopAll, openNotch, teleprompter, recordSkill, askAutm

    var id: String { rawValue }

    var title: String {
        switch self {
        case .talk: "Talk"
        case .dictate: "Dictate"
        case .stop: "Stop the current task"
        case .stopAll: "Stop everything"
        case .openNotch: "Open or close the notch"
        case .teleprompter: "Teleprompter: start / pause"
        case .recordSkill: "Record a skill / Done"
        case .askAutm: "Ask Autm (type)"
        }
    }

    var detail: String {
        switch self {
        case .talk: "Hold, speak, release"
        case .dictate: "Types what you say where your cursor is (hold or press: Settings › Dictation)"
        case .stop: "Works even if Autm is stuck"
        case .stopAll: "Also clears waiting tasks"
        case .openNotch: "Show the widgets without hovering"
        case .teleprompter: "Rolls the script you loaded"
        case .recordSkill: "Starts recording; press again to learn it"
        case .askAutm: "Opens the notch on Ask Autm, ready to type"
        }
    }

    var defaultCombo: KeyCombo? {
        switch self {
        case .talk: KeyCombo(keyCode: UInt32(kVK_Space), modifiers: UInt32(optionKey))
        case .dictate: KeyCombo(keyCode: UInt32(kVK_Space), modifiers: UInt32(controlKey | optionKey))
        case .stop: KeyCombo(keyCode: UInt32(kVK_Escape), modifiers: UInt32(optionKey))
        case .stopAll: KeyCombo(keyCode: UInt32(kVK_Escape), modifiers: UInt32(optionKey | shiftKey))
        case .openNotch: KeyCombo(keyCode: UInt32(kVK_Space), modifiers: UInt32(optionKey | shiftKey))
        case .teleprompter, .recordSkill, .askAutm: nil
        }
    }
}

/// The shortcut for every action, saved in UserDefaults ("" = no shortcut). While a shortcut is being
/// recorded in Settings, the global ones are paused so pressing ⌥Space records it instead of talking.
@Observable
final class HotkeySettings {
    static let shared = HotkeySettings()

    private(set) var combos: [ShortcutAction: KeyCombo] = [:]
    var recording = false { didSet { changed() } }
    @ObservationIgnored private var observers: [() -> Void] = []

    /// Called whenever a shortcut changes (or recording starts / stops).
    func observe(_ handler: @escaping () -> Void) { observers.append(handler) }
    private func changed() { observers.forEach { $0() } }

    /// Register `hotkey` for `action` (unregistered while recording or when it has no shortcut).
    func bind(_ hotkey: Hotkey, to action: ShortcutAction) {
        let apply = { [weak self, weak hotkey] in
            guard let self, let hotkey else { return }
            if let c = self.combos[action], !self.recording {
                hotkey.register(keyCode: c.keyCode, modifiers: c.modifiers)
            } else {
                hotkey.unregister()
            }
        }
        apply()
        observe(apply)
    }

    private init() {
        for a in ShortcutAction.allCases {
            if let raw = UserDefaults.standard.string(forKey: key(a)) {
                let parts = raw.split(separator: ",").compactMap { UInt32($0) }
                if parts.count == 2 { combos[a] = KeyCombo(keyCode: parts[0], modifiers: parts[1]) }
            } else if let d = a.defaultCombo {
                combos[a] = d
            }
        }
    }

    func combo(_ a: ShortcutAction) -> KeyCombo? { combos[a] }

    func set(_ a: ShortcutAction, _ combo: KeyCombo?) {
        combos[a] = combo
        UserDefaults.standard.set(combo.map { "\($0.keyCode),\($0.modifiers)" } ?? "", forKey: key(a))
        changed()
    }

    func reset() {
        for a in ShortcutAction.allCases {
            UserDefaults.standard.removeObject(forKey: key(a))
            combos[a] = a.defaultCombo
        }
        changed()
    }

    /// Another action already using this combo.
    func clash(_ combo: KeyCombo, except a: ShortcutAction) -> ShortcutAction? {
        ShortcutAction.allCases.first { $0 != a && combos[$0] == combo }
    }

    /// Combos macOS (or most apps) already own.
    static func reserved(_ combo: KeyCombo) -> String? {
        let cmd = UInt32(cmdKey)
        if combo.modifiers == cmd && combo.keyCode == UInt32(kVK_Space) { return "Spotlight uses ⌘Space" }
        if combo.modifiers == cmd && combo.keyCode == UInt32(kVK_Tab) { return "⌘Tab switches apps" }
        if combo.modifiers == cmd && [kVK_ANSI_Q, kVK_ANSI_W, kVK_ANSI_C, kVK_ANSI_V, kVK_ANSI_X, kVK_ANSI_Z, kVK_ANSI_A, kVK_ANSI_S]
            .map({ UInt32($0) }).contains(combo.keyCode) { return "Every app uses \(combo.text)" }
        if combo.modifiers == UInt32(controlKey) && combo.keyCode == UInt32(kVK_Space) { return "⌃Space switches input sources" }
        return nil
    }

    private func key(_ a: ShortcutAction) -> String { "shortcut.\(a.rawValue)" }
}
