import AppKit
import ApplicationServices

/// Executes `act` requests (spec 9): click, type, key, scroll, launch_app, menu, ax_action, drag, hover.
/// Input goes through CGEvent / AX from the signed app, which holds the Accessibility grant.
nonisolated enum Actions {
    struct Failure: Error {
        let code: ErrorCode
        let message: String
    }

    static func perform(_ act: Act) async throws {
        let args = act.args
        if act.action != .launchApp { try requireTrust() }
        try SafetyGate.check(act)                          // Swift's own guardrail, whatever Python sent
        defer { SnapshotCache.shared.invalidateAll() }     // whatever we did, re-read next time
        if let (point, kind) = cursorTarget(act) {          // Autm's own cursor goes there first, so you see it
            await AgentCursor.shared.show(at: point, kind)
        }
        switch act.action {
        case .launchApp:
            guard let id = args["bundle_id"]?.text else { throw Failure(code: .invalidArgs, message: "launch_app needs bundle_id") }
            try await launch(id)
        case .click:
            try requireTrust()
            try click(args)
        case .type:
            try requireTrust()
            guard let text = args["text"]?.text else { throw Failure(code: .invalidArgs, message: "type needs text") }
            type(await MainActor.run { SnippetStore.shared.expand(text) })   // your snippets, in anything Autm types
        case .key:
            try requireTrust()
            guard let combo = args["combo"]?.text else { throw Failure(code: .invalidArgs, message: "key needs combo") }
            try key(combo)
        case .scroll:
            try requireTrust()
            try scroll(args)
        case .menu:
            try requireTrust()
            try menu(args)
        case .axAction:
            try requireTrust()
            try axAction(args)
        case .drag:
            try requireTrust()
            try drag(args)
        case .hover:
            try requireTrust()
            try hover(args)
        }
    }

    /// Where Autm's cursor should go for this action: the element, the point, or the field being typed into.
    private static func cursorTarget(_ act: Act) -> (CGPoint, AgentCursor.Kind)? {
        let args = act.args
        switch act.action {
        case .click, .scroll, .axAction, .drag, .hover:
            let kind: AgentCursor.Kind = act.action == .scroll ? .scroll : .click
            if let id = args["node_id"]?.text, let el = NodeRegistry.shared.element(id), let c = AXTree.center(of: el) {
                return (c, kind)
            }
            if let x = args["x"]?.number, let y = args["y"]?.number { return (CGPoint(x: x, y: y), kind) }
            return nil
        case .type, .key:
            let system = AXUIElementCreateSystemWide()
            guard let focused = AXTree.copy(system, kAXFocusedUIElementAttribute) else { return nil }
            return AXTree.leading(of: focused as! AXUIElement).map { ($0, act.action == .type ? .type : .key) }
        default:
            return nil
        }
    }

    // MARK: menu / ax_action

    /// `{path: "Format › Font › Bold"}` (or a list), on `bundle_id` or the frontmost app.
    private static func menu(_ args: [String: JSONValue]) throws {
        var path: [String] = []
        switch args["path"] {
        case .string(let s): path = s.components(separatedBy: CharacterSet(charactersIn: "›>")).map {
            $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        case .array(let list): path = list.compactMap(\.text)
        default: break
        }
        guard !path.isEmpty else { throw Failure(code: .invalidArgs, message: "menu needs path") }
        guard let app = AXTree.runningApp(args["bundle_id"]?.text ?? "frontmost") else {
            throw Failure(code: .appNotFound, message: "that app isn't running")
        }
        guard Menus.press(app: AXUIElementCreateApplication(app.processIdentifier), path: path) else {
            throw Failure(code: .nodeNotFound, message: "no menu item \(path.joined(separator: " › "))")
        }
    }

    /// `{node_id, name}`: perform a named AX action ("increment", "showmenu", "AXConfirm"...).
    private static func axAction(_ args: [String: JSONValue]) throws {
        guard let id = args["node_id"]?.text, let raw = args["name"]?.text else {
            throw Failure(code: .invalidArgs, message: "ax_action needs node_id and name")
        }
        guard let element = NodeRegistry.shared.element(id) else {
            throw Failure(code: .nodeNotFound, message: "\(id) isn't in the latest tree")
        }
        var names: CFArray?
        AXUIElementCopyActionNames(element, &names)
        let available = (names as? [String]) ?? []
        let want = raw.lowercased().replacingOccurrences(of: "ax", with: "", options: .anchored)
        guard let name = available.first(where: { $0.lowercased().replacingOccurrences(of: "ax", with: "", options: .anchored) == want }) else {
            throw Failure(code: .unsupported, message: "\(id) can't \(raw)")
        }
        let result = AXUIElementPerformAction(element, name as CFString)
        guard result == .success else {
            throw Failure(code: .unsupported, message: "\(raw) failed (\(result.rawValue))")
        }
    }

    private static func requireTrust() throws {
        guard AXIsProcessTrusted() else {
            throw Failure(code: .permissionDenied, message: "Accessibility isn't allowed for Autm")
        }
    }

    // MARK: click

    private static func click(_ args: [String: JSONValue]) throws {
        let button = args["button"]?.text ?? "left"
        let count = max(1, Int(args["count"]?.number ?? 1))
        if let id = args["node_id"]?.text {
            guard let element = NodeRegistry.shared.element(id) else {
                throw Failure(code: .nodeNotFound, message: "\(id) isn't in the latest tree")
            }
            // pressing through AX is precise and works even if something overlaps the element
            if button == "left", count == 1, args["anchor"] == nil, supports(element, kAXPressAction),
               AXUIElementPerformAction(element, kAXPressAction as CFString) == .success {
                return
            }
            guard let point = args["anchor"]?.text == "leading" ? AXTree.leading(of: element) : AXTree.center(of: element) else {
                throw Failure(code: .nodeNotFound, message: "\(id) has no position")
            }
            postClick(at: point, right: button == "right", count: count)
        } else if let x = args["x"]?.number, let y = args["y"]?.number {
            postClick(at: CGPoint(x: x, y: y), right: button == "right", count: count)
        } else {
            throw Failure(code: .invalidArgs, message: "click needs node_id or x,y")
        }
    }

    private static func supports(_ element: AXUIElement, _ action: String) -> Bool {
        var names: CFArray?
        guard AXUIElementCopyActionNames(element, &names) == .success, let list = names as? [String] else { return false }
        return list.contains(action)
    }

    /// Where your pointer is now (global, top-left origin), to put it back after a posted click or drag.
    private static func pointerNow() -> CGPoint {
        let height = NSScreen.screens.first?.frame.height ?? 0
        return CGEvent(source: nil)?.location ?? CGPoint(x: NSEvent.mouseLocation.x, y: height - NSEvent.mouseLocation.y)
    }

    private static func restorePointer(_ point: CGPoint) {
        guard AgentCursor.enabled else { return }       // Autm shows its own cursor; yours goes back
        usleep(30_000)
        CGWarpMouseCursorPosition(point)
        CGAssociateMouseAndMouseCursorPosition(1)
    }

    private static func postClick(at point: CGPoint, right: Bool, count: Int) {
        // a posted click needs the pointer there; put yours back where it was right after (Autm has its own)
        let yours = pointerNow()
        defer { restorePointer(yours) }
        let source = CGEventSource(stateID: .hidSystemState)
        let (downType, upType, button): (CGEventType, CGEventType, CGMouseButton) =
            right ? (.rightMouseDown, .rightMouseUp, .right) : (.leftMouseDown, .leftMouseUp, .left)
        CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?
            .post(tap: .cghidEventTap)
        for i in 1...count {
            for type in [downType, upType] {
                let event = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: button)
                event?.setIntegerValueField(.mouseEventClickState, value: Int64(i))
                event?.post(tap: .cghidEventTap)
            }
        }
    }

    // MARK: drag / hover

    /// A point from `{<id>}` (an element in the latest tree) or `{<x>, <y>}` (global screen points); nil if neither.
    private static func point(_ args: [String: JSONValue], id: String, x: String, y: String) throws -> CGPoint? {
        if let nodeID = args[id]?.text {
            guard let element = NodeRegistry.shared.element(nodeID), let center = AXTree.center(of: element) else {
                throw Failure(code: .nodeNotFound, message: "\(nodeID) isn't in the latest tree")
            }
            return center
        }
        if let px = args[x]?.number, let py = args[y]?.number { return CGPoint(x: px, y: py) }
        return nil
    }

    private static func postMouse(_ source: CGEventSource?, _ type: CGEventType, _ at: CGPoint) {
        CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: at, mouseButton: .left)?
            .post(tap: .cghidEventTap)
    }

    /// `{node_id | x,y}` to `{to_node_id | to_x,to_y}`: press, move there in small steps, release. What the
    /// computer-use plugin used to do for Autopilot, now Autm's own and through SafetyGate.
    private static func drag(_ args: [String: JSONValue]) throws {
        guard let from = try point(args, id: "node_id", x: "x", y: "y"),
              let to = try point(args, id: "to_node_id", x: "to_x", y: "to_y") else {
            throw Failure(code: .invalidArgs, message: "drag needs node_id or x,y and to_node_id or to_x,to_y")
        }
        let yours = pointerNow()
        defer { restorePointer(yours) }
        let source = CGEventSource(stateID: .hidSystemState)
        postMouse(source, .mouseMoved, from)
        postMouse(source, .leftMouseDown, from)
        usleep(80_000)                                   // a press long enough to pick the thing up
        let steps = 14
        for i in 1...steps {
            let t = CGFloat(i) / CGFloat(steps)
            postMouse(source, .leftMouseDragged, CGPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t))
            usleep(12_000)
        }
        usleep(60_000)
        postMouse(source, .leftMouseUp, to)
    }

    /// `{node_id | x,y}`: the pointer moves there and stays (a hover menu, a tooltip).
    private static func hover(_ args: [String: JSONValue]) throws {
        guard let at = try point(args, id: "node_id", x: "x", y: "y") else {
            throw Failure(code: .invalidArgs, message: "hover needs node_id or x,y")
        }
        postMouse(CGEventSource(stateID: .hidSystemState), .mouseMoved, at)
    }

    // MARK: type / key

    /// Type text into the app in front (a spoken "insert my address").
    static func insert(_ text: String) throws {
        try requireTrust()
        type(text)
    }

    /// Paste `text` where the cursor is (⌘V), then put back what was on the clipboard before. Faster
    /// than typing for long text, and handles any character.
    static func paste(_ text: String) throws {
        try requireTrust()
        let pb = NSPasteboard.general
        let saved: [[NSPasteboard.PasteboardType: Data]] = (pb.pasteboardItems ?? []).map { item in
            Dictionary(uniqueKeysWithValues: item.types.compactMap { t in item.data(forType: t).map { (t, $0) } })
        }
        pb.clearContents()
        pb.setString(text, forType: .string)
        pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))   // not clipboard history
        let changed = pb.changeCount
        let source = CGEventSource(stateID: .hidSystemState)
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: source, virtualKey: 9, keyDown: down)      // V
            e?.flags = .maskCommand
            e?.post(tap: .cghidEventTap)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            guard pb.changeCount == changed else { return }       // something else copied meanwhile: leave it
            pb.clearContents()
            for item in saved where !item.isEmpty {
                let restored = NSPasteboardItem()
                for (t, d) in item { restored.setData(d, forType: t) }
                pb.writeObjects([restored])
            }
        }
    }

    private static func type(_ text: String) {
        let source = CGEventSource(stateID: .hidSystemState)
        let units = Array(text.utf16)
        for start in stride(from: 0, to: units.count, by: 16) {
            let chunk = Array(units[start..<min(start + 16, units.count)])
            for down in [true, false] {
                let event = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down)
                event?.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: chunk)
                event?.post(tap: .cghidEventTap)
            }
            usleep(8_000)    // let the target app keep up
        }
    }

    static func key(_ combo: String) throws {
        var flags: CGEventFlags = []
        var code: CGKeyCode?
        for part in combo.lowercased().split(separator: "+").map({ $0.trimmingCharacters(in: .whitespaces) }) {
            switch part {
            case "cmd", "command": flags.insert(.maskCommand)
            case "shift": flags.insert(.maskShift)
            case "opt", "option", "alt": flags.insert(.maskAlternate)
            case "ctrl", "control": flags.insert(.maskControl)
            case "fn": flags.insert(.maskSecondaryFn)
            default:
                guard let k = keyCodes[part] else { throw Failure(code: .invalidArgs, message: "unknown key \"\(part)\"") }
                code = k
            }
        }
        guard let code else { throw Failure(code: .invalidArgs, message: "no key in \"\(combo)\"") }
        let source = CGEventSource(stateID: .hidSystemState)
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
            event?.flags = flags
            event?.post(tap: .cghidEventTap)
        }
    }

    /// US ANSI virtual key codes.
    private static let keyCodes: [String: CGKeyCode] = {
        var map: [String: CGKeyCode] = [
            "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11,
            "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21,
            "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31,
            "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42,
            ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
            "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
            "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115, "end": 119,
            "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
        ]
        let fkeys: [CGKeyCode] = [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111]
        for (i, k) in fkeys.enumerated() { map["f\(i + 1)"] = k }
        return map
    }()

    // MARK: scroll / launch

    /// dy > 0 scrolls the content down (like a web page's scrollBy), dx > 0 scrolls right.
    private static func scroll(_ args: [String: JSONValue]) throws {
        let dx = args["dx"]?.number ?? 0
        let dy = args["dy"]?.number ?? 0
        let source = CGEventSource(stateID: .hidSystemState)
        if let id = args["node_id"]?.text {
            guard let element = NodeRegistry.shared.element(id), let point = AXTree.center(of: element) else {
                throw Failure(code: .nodeNotFound, message: "\(id) isn't in the latest tree")
            }
            CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?
                .post(tap: .cghidEventTap)
        } else if let x = args["x"]?.number, let y = args["y"]?.number {      // scroll that part of the screen
            CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left)?
                .post(tap: .cghidEventTap)
        }
        CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 2,
                wheel1: Int32(-dy), wheel2: Int32(-dx), wheel3: 0)?
            .post(tap: .cghidEventTap)
    }

    private static func launch(_ bundleID: String) async throws {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else {
            throw Failure(code: .appNotFound, message: "no app with bundle id \(bundleID)")
        }
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        _ = try await NSWorkspace.shared.openApplication(at: url, configuration: config)
    }
}

nonisolated extension JSONValue {
    var text: String? { if case .string(let s) = self { s } else { nil } }
    var number: Double? { if case .number(let n) = self { n } else { nil } }
}
