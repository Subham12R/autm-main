import AppKit
import ApplicationServices

/// Reads an app's Accessibility tree into a semantic snapshot of protocol `AXNode`s (spec 9):
/// besides role/title/value/frame, each node carries its real `label`, a `context` breadcrumb,
/// a normalized `kind`, its state, its AX `actions`, a stable `identifier` and (menu items)
/// a `shortcut`. AX calls block, so this runs off the main actor.
nonisolated enum AXTree {
    enum Failure: Error {
        case notTrusted, appNotFound
    }

    /// Hard ceiling regardless of what the backend asks for.
    static let nodeCap = 2000

    private static let attributes: [String] = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXTitleAttribute, kAXDescriptionAttribute,
        kAXPlaceholderValueAttribute, kAXHelpAttribute, kAXValueAttribute, kAXPositionAttribute,
        kAXSizeAttribute, kAXEnabledAttribute, kAXFocusedAttribute, kAXChildrenAttribute,
        "AXIdentifier", kAXTitleUIElementAttribute, "AXLabelUIElements", kAXSelectedAttribute,
        kAXExpandedAttribute, kAXMenuItemCmdCharAttribute, kAXMenuItemCmdModifiersAttribute,
        kAXMenuItemCmdVirtualKeyAttribute,
    ]

    /// Roles worth asking for action names (one extra IPC each, so not for every group).
    private static let actionable: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXComboBox",
        "AXMenuItem", "AXMenuBarItem", "AXLink", "AXTab", "AXSlider", "AXIncrementor", "AXDisclosureTriangle",
        "AXRow", "AXCell", "AXTextField", "AXTextArea", "AXSearchField", "AXSegmentedControl", "AXColorWell",
        "AXDateField", "AXStepper", "AXDockItem",
    ]

    static let dockPrefix = "dock"

    /// `app` is "frontmost" or a bundle id.
    static func snapshot(app: String, maxDepth: Int, maxNodes: Int, includeMenus: Bool = false,
                         register: Bool = true) throws -> (bundleID: String, nodes: [AXNode]) {
        guard AXIsProcessTrusted() else { throw Failure.notTrusted }
        guard let running = runningApp(app) else { throw Failure.appNotFound }

        let root = AXUIElementCreateApplication(running.processIdentifier)
        AXUIElementSetMessagingTimeout(root, 1.0)        // a hung app must not stall us
        Unlock.ensure(root, pid: running.processIdentifier)

        // the Dock's ids get their own prefix and sit beside the frontmost app's in the registry
        let isDock = running.bundleIdentifier == "com.apple.dock"
        var emitter = Emitter(budget: min(max(1, maxNodes), nodeCap), prefix: isDock ? dockPrefix : "n")
        // windows only (focused first); the menu bar is opt-in
        var windows = (copy(root, kAXWindowsAttribute) as? [AXUIElement]) ?? []
        if let focused = copy(root, kAXFocusedWindowAttribute) {
            let f = focused as! AXUIElement
            windows.removeAll { CFEqual($0, f) }
            windows.insert(f, at: 0)
        }
        // the Dock (and other window-less UI like it) has no windows: its icons hang off the app element
        // itself (an AXList of AXDockItems). Reading only windows is why the agent couldn't see the Dock.
        if windows.isEmpty, isDock {
            windows = ((copy(root, kAXChildrenAttribute) as? [AXUIElement]) ?? []).filter {
                (copy($0, kAXRoleAttribute) as? String) != "AXMenuBar"
            }
        }
        let cache = SnapshotCache.shared
        var nodes: [AXNode] = []
        for window in windows {
            let budget = emitter.budget
            let built = cache.window(window, pid: running.processIdentifier) {
                var builder = Builder(maxDepth: maxDepth, budget: budget)
                return builder.build(window, depth: 1, context: [])
            }
            guard let built, let node = emitter.emit(built) else { break }
            nodes.append(node)
        }
        cache.forget(except: windows, pid: running.processIdentifier)
        if includeMenus, let menus = Menus.flatten(root, budget: emitter.budget) {
            if let node = emitter.emit(menus) { nodes.append(node) }
        }
        if register {
            if isDock {
                NodeRegistry.shared.replace(prefix: dockPrefix, with: emitter.registry)
            } else {
                NodeRegistry.shared.replace(with: emitter.registry)
            }
        }
        return (running.bundleIdentifier ?? app, nodes)
    }

    /// One element described on its own (label, context from its ancestors, no children).
    /// Used by the recorder for the exact element you clicked.
    static func describe(_ element: AXUIElement) -> AXNode {
        let context = ancestry(of: element)
        var builder = Builder(maxDepth: 0, budget: 1)
        let built = builder.build(element, depth: 0, context: context)
        var emitter = Emitter(budget: 1)
        return built.flatMap { emitter.emit($0) }
            ?? AXNode(id: "n0", role: "AXUnknown", frame: [0, 0, 0, 0], enabled: true, focused: false, children: [])
    }

    static func runningApp(_ app: String) -> NSRunningApplication? {
        if app == "frontmost" { return NSWorkspace.shared.frontmostApplication }
        return NSRunningApplication.runningApplications(withBundleIdentifier: app).first
    }

    // MARK: Building

    /// A built node that still holds its live element, so a cached window can be re-emitted
    /// with fresh ids (ids are only valid within one response).
    final class Built: @unchecked Sendable {
        let element: AXUIElement
        var node: AXNode           // id and children filled in by Emitter
        var children: [Built]

        init(element: AXUIElement, node: AXNode, children: [Built]) {
            self.element = element
            self.node = node
            self.children = children
        }

        var count: Int { 1 + children.reduce(0) { $0 + $1.count } }
    }

    /// Assigns ids and builds the registry for one response, within the node budget.
    struct Emitter {
        var budget: Int
        var registry: [String: AXUIElement] = [:]
        private var nextID = 0
        private let prefix: String

        init(budget: Int, prefix: String = "n") {
            self.budget = budget
            self.prefix = prefix
        }

        mutating func emit(_ built: Built) -> AXNode? {
            guard budget > 0 else { return nil }
            budget -= 1
            var node = built.node
            node.id = "\(prefix)\(nextID)"
            nextID += 1
            registry[node.id] = built.element
            var kids: [AXNode] = []
            for child in built.children {
                guard let k = emit(child) else { break }
                kids.append(k)
            }
            node.children = kids
            return node
        }
    }

    struct Builder {
        let maxDepth: Int
        var budget: Int

        mutating func build(_ element: AXUIElement, depth: Int, context: [String]) -> Built? {
            guard budget > 0 else { return nil }
            budget -= 1
            let a = AXTree.values(of: element)
            let role = a[kAXRoleAttribute] as? String ?? "AXUnknown"
            let subrole = a[kAXSubroleAttribute] as? String
            let secure = subrole == kAXSecureTextFieldSubrole
            let title = AXTree.label(a)

            var node = AXNode(id: "", role: role,
                              title: title,
                              value: secure ? nil : AXTree.stringValue(a[kAXValueAttribute]),   // never read secure fields
                              frame: AXTree.frame(a),
                              enabled: a[kAXEnabledAttribute] as? Bool ?? true,
                              focused: a[kAXFocusedAttribute] as? Bool ?? false,
                              children: [])
            node.kind = AXTree.kind(role: role, subrole: subrole)
            node.context = context.isEmpty ? nil : context.suffix(3).joined(separator: " › ")
            node.identifier = (a["AXIdentifier"] as? String).flatMap { $0.isEmpty ? nil : String($0.prefix(120)) }
            node.label = AXTree.realLabel(a) ?? title
            node.selected = a[kAXSelectedAttribute] as? Bool
            node.expanded = a[kAXExpandedAttribute] as? Bool
            if role == "AXCheckBox" || role == "AXRadioButton" || subrole == "AXToggle" || subrole == "AXSwitch" {
                node.checked = (a[kAXValueAttribute] as? NSNumber).map { $0.intValue != 0 }
                node.value = nil
            }
            if role == "AXMenuItem" { node.shortcut = AXTree.shortcut(a) }
            if AXTree.actionable.contains(role) { node.actions = AXTree.actionNames(element) }

            var children: [Built] = []
            if depth < maxDepth, let kids = a[kAXChildrenAttribute] as? [AXUIElement] {
                let inner = AXTree.crumb(role: role, subrole: subrole, a: a).map { context + [$0] } ?? context
                for kid in kids {
                    guard let child = build(kid, depth: depth + 1, context: inner) else { break }
                    children.append(child)
                }
                nearbyLabels(children)
            }
            return Built(element: element, node: node, children: children)
        }

        /// Unlabelled fields take the closest static text to their left (same row) or just above.
        private func nearbyLabels(_ siblings: [Built]) {
            let texts = siblings.filter { $0.node.role == "AXStaticText" && ($0.node.value ?? $0.node.title) != nil }
            guard !texts.isEmpty else { return }
            for s in siblings where s.node.kind == "field" || s.node.kind == "popup" || s.node.kind == "search" {
                let placeholderOnly = s.node.label == nil || s.node.label == s.node.title && s.node.title == placeholder(s)
                guard placeholderOnly, s.node.frame.count == 4 else { continue }
                let (x, y, _, h) = (s.node.frame[0], s.node.frame[1], s.node.frame[2], s.node.frame[3])
                var best: (Double, String)?
                for t in texts where t.node.frame.count == 4 {
                    let (tx, ty, tw, th) = (t.node.frame[0], t.node.frame[1], t.node.frame[2], t.node.frame[3])
                    let text = t.node.value ?? t.node.title ?? ""
                    var d: Double?
                    if abs((ty + th / 2) - (y + h / 2)) < max(h, th) / 2 + 4, tx + tw <= x + 4 {
                        d = x - (tx + tw)                                       // left, same row
                    } else if ty + th <= y + 4, y - (ty + th) < 40, abs(tx - x) < 60 {
                        d = (y - (ty + th)) * 1.5 + abs(tx - x) * 0.2            // just above
                    }
                    if let d, d < 160, best == nil || d < best!.0 { best = (d, text) }
                }
                if let best { s.node.label = String(best.1.prefix(120)) }
            }
        }

        private func placeholder(_ b: Built) -> String? {
            AXTree.copy(b.element, kAXPlaceholderValueAttribute) as? String
        }
    }

    /// Breadcrumb for elements up from `element` (used for a single described element).
    private static func ancestry(of element: AXUIElement) -> [String] {
        var parts: [String] = []
        var current = copy(element, kAXParentAttribute).map { $0 as! AXUIElement }
        var hops = 0
        while let el = current, hops < 30 {
            let a = values(of: el)
            let role = a[kAXRoleAttribute] as? String ?? ""
            if role == "AXApplication" { break }
            if let c = crumb(role: role, subrole: a[kAXSubroleAttribute] as? String, a: a) { parts.insert(c, at: 0) }
            current = copy(el, kAXParentAttribute).map { $0 as! AXUIElement }
            hops += 1
        }
        return parts
    }

    /// The part of the breadcrumb an ancestor contributes, if any.
    static func crumb(role: String, subrole: String?, a: [String: Any]) -> String? {
        let name = (a[kAXTitleAttribute] as? String).flatMap { $0.isEmpty ? nil : $0 }
            ?? (a[kAXDescriptionAttribute] as? String).flatMap { $0.isEmpty ? nil : $0 }
        let short = name.map { String($0.prefix(40)) }
        switch role {
        case "AXWindow":
            if subrole == "AXDialog" || subrole == "AXSystemDialog" { return short.map { "Dialog: \($0)" } ?? "Dialog" }
            return short
        case "AXSheet": return short.map { "Sheet: \($0)" } ?? "Sheet"
        case "AXToolbar": return "Toolbar"
        case "AXPopover": return short.map { "Popover: \($0)" } ?? "Popover"
        case "AXMenu": return short
        case "AXTabGroup": return short.map { "Tabs: \($0)" }
        case "AXOutline" where subrole == "AXSourceList": return "Sidebar"
        case "AXList" where subrole == nil && name == nil && AXTree.dockList(a): return "Dock"
        case "AXTable", "AXOutline", "AXList", "AXBrowser": return short ?? "List"
        case "AXWebArea": return short.map { "Page: \($0)" } ?? "Page"
        case "AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea", "AXRadioGroup":
            return short
        default: return nil
        }
    }

    /// The Dock's icon list: a bare AXList whose children are AXDockItems.
    static func dockList(_ a: [String: Any]) -> Bool {
        guard let kids = a[kAXChildrenAttribute] as? [AXUIElement], let first = kids.first else { return false }
        return (copy(first, kAXRoleAttribute) as? String) == "AXDockItem"
    }

    static func kind(role: String, subrole: String?) -> String {
        switch role {
        case "AXDockItem":                       // an app, folder, the Bin; the separator isn't usable
            return subrole == "AXSeparatorDockItem" ? "group" : "button"
        case "AXButton", "AXMenuButton", "AXDisclosureTriangle", "AXIncrementor", "AXStepper":
            return subrole == "AXTabButton" ? "tab" : (subrole == "AXToggle" || subrole == "AXSwitch" ? "checkbox" : "button")
        case "AXTextField", "AXTextArea", "AXComboBox", "AXDateField":
            return subrole == "AXSearchField" ? "search" : "field"
        case "AXSearchField": return "search"
        case "AXRow", "AXOutlineRow": return "row"
        case "AXCell": return "cell"
        case "AXTab", "AXTabButton": return "tab"
        case "AXRadioButton": return subrole == "AXTabButton" ? "tab" : "radio"
        case "AXMenuItem", "AXMenuBarItem": return "menuitem"
        case "AXCheckBox": return "checkbox"
        case "AXPopUpButton": return "popup"
        case "AXLink": return "link"
        case "AXSlider", "AXScrollBar", "AXValueIndicator": return "slider"
        case "AXStaticText", "AXHeading": return "text"
        case "AXImage": return "image"
        case "AXWindow", "AXSheet": return "window"
        default: return "group"
        }
    }

    // MARK: Attribute helpers

    static func values(of element: AXUIElement) -> [String: Any] {
        var raw: CFArray?
        let names = attributes as CFArray
        guard AXUIElementCopyMultipleAttributeValues(element, names, AXCopyMultipleAttributeOptions(), &raw) == .success,
              let list = raw as? [Any] else { return [:] }
        var out: [String: Any] = [:]
        for (name, value) in zip(attributes, list) {
            // missing attributes come back as AXValue errors; skip them
            if CFGetTypeID(value as CFTypeRef) == AXValueGetTypeID(),
               AXValueGetType(value as! AXValue) == .axError { continue }
            out[name] = value
        }
        return out
    }

    static func copy(_ element: AXUIElement, _ attribute: String) -> CFTypeRef? {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success ? value : nil
    }

    static func label(_ a: [String: Any]) -> String? {
        for key in [kAXTitleAttribute, kAXDescriptionAttribute, kAXPlaceholderValueAttribute, kAXHelpAttribute] {
            if let s = a[key] as? String, !s.isEmpty { return String(s.prefix(200)) }
        }
        return nil
    }

    /// The label the app itself links to: AXTitleUIElement, then AXLabelUIElements; then the
    /// element's own title/description. nil when only a placeholder/help is available, so the
    /// caller can look for nearby text first.
    private static func realLabel(_ a: [String: Any]) -> String? {
        if let t = a[kAXTitleUIElementAttribute], CFGetTypeID(t as CFTypeRef) == AXUIElementGetTypeID() {
            if let s = text(of: t as! AXUIElement) { return s }
        }
        if let list = a["AXLabelUIElements"] as? [AXUIElement] {
            let parts = list.compactMap { text(of: $0) }
            if !parts.isEmpty { return String(parts.joined(separator: " ").prefix(120)) }
        }
        for key in [kAXTitleAttribute, kAXDescriptionAttribute] {
            if let s = a[key] as? String, !s.isEmpty { return String(s.prefix(200)) }
        }
        return nil
    }

    private static func text(of element: AXUIElement) -> String? {
        for key in [kAXValueAttribute, kAXTitleAttribute, kAXDescriptionAttribute] {
            if let s = copy(element, key) as? String, !s.isEmpty { return String(s.prefix(120)) }
        }
        return nil
    }

    static func stringValue(_ v: Any?) -> String? {
        switch v {
        case let s as String: return s.isEmpty ? nil : String(s.prefix(200))
        case let n as NSNumber: return n.stringValue
        default: return nil
        }
    }

    static func frame(_ a: [String: Any]) -> [Double] {
        var point = CGPoint.zero
        var size = CGSize.zero
        if let p = a[kAXPositionAttribute] { AXValueGetValue(p as! AXValue, .cgPoint, &point) }
        if let s = a[kAXSizeAttribute] { AXValueGetValue(s as! AXValue, .cgSize, &size) }
        return [point.x, point.y, size.width, size.height].map { (Double($0) * 10).rounded() / 10 }
    }

    static func actionNames(_ element: AXUIElement) -> [String]? {
        var names: CFArray?
        guard AXUIElementCopyActionNames(element, &names) == .success, let list = names as? [String], !list.isEmpty else {
            return nil
        }
        // "AXPress" -> "press"; Electron sometimes lists custom actions with long descriptions
        return list.prefix(8).map { String($0.removingPrefix("AX").lowercased().prefix(40)) }
    }

    /// Menu item shortcut as a key combo, e.g. "cmd+shift+n".
    private static func shortcut(_ a: [String: Any]) -> String? {
        guard let char = (a[kAXMenuItemCmdCharAttribute] as? String), !char.isEmpty else { return nil }
        let mods = (a[kAXMenuItemCmdModifiersAttribute] as? NSNumber)?.intValue ?? 0
        // kAXMenuItemModifier*: shift=1, option=2, control=4, noCommand=8
        var parts: [String] = []
        if mods & 4 != 0 { parts.append("ctrl") }
        if mods & 2 != 0 { parts.append("opt") }
        if mods & 1 != 0 { parts.append("shift") }
        if mods & 8 == 0 { parts.append("cmd") }
        parts.append(char.lowercased())
        return parts.joined(separator: "+")
    }

    /// Center of an element in global top-left coordinates (CGEvent space).
    /// A point just inside the left edge, vertically centered: for list rows whose middle is a
    /// link (Spotify's album column), so a double-click plays the row instead of following the link.
    static func leading(of element: AXUIElement) -> CGPoint? {
        guard let p = copy(element, kAXPositionAttribute), let s = copy(element, kAXSizeAttribute) else { return nil }
        var point = CGPoint.zero
        var size = CGSize.zero
        AXValueGetValue(p as! AXValue, .cgPoint, &point)
        AXValueGetValue(s as! AXValue, .cgSize, &size)
        return CGPoint(x: point.x + min(28, size.width * 0.1), y: point.y + size.height / 2)
    }

    static func center(of element: AXUIElement) -> CGPoint? {
        guard let p = copy(element, kAXPositionAttribute), let s = copy(element, kAXSizeAttribute) else { return nil }
        var point = CGPoint.zero
        var size = CGSize.zero
        AXValueGetValue(p as! AXValue, .cgPoint, &point)
        AXValueGetValue(s as! AXValue, .cgSize, &size)
        return CGPoint(x: point.x + size.width / 2, y: point.y + size.height / 2)
    }
}

// MARK: - Electron / Chromium unlock

/// Chromium and Electron apps (Spotify, Slack, Chrome...) only build their AX tree once someone
/// asks: set AXManualAccessibility (Electron) and AXEnhancedUserInterface (Chromium) once per
/// process, then give it a moment to populate.
nonisolated enum Unlock {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var done: Set<pid_t> = []

    static func ensure(_ app: AXUIElement, pid: pid_t) {
        let first = lock.withLock { done.insert(pid).inserted }
        guard first else { return }
        let a = AXUIElementSetAttributeValue(app, "AXManualAccessibility" as CFString, kCFBooleanTrue)
        let b = AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
        if a == .success || b == .success {
            usleep(150_000)                     // let the renderer publish its tree, then read
        }
    }
}

// MARK: - Menus

/// The menu bar flattened to AXMenuItem nodes whose `context` is their path ("Format › Font").
nonisolated enum Menus {
    static func flatten(_ app: AXUIElement, budget: Int) -> AXTree.Built? {
        guard budget > 1, let bar = AXTree.copy(app, kAXMenuBarAttribute) else { return nil }
        let barElement = bar as! AXUIElement
        var left = budget - 1
        var items: [AXTree.Built] = []
        let tops = (AXTree.copy(barElement, kAXChildrenAttribute) as? [AXUIElement]) ?? []
        for top in tops.dropFirst() {           // skip the Apple menu
            guard left > 0 else { break }
            let title = AXTree.copy(top, kAXTitleAttribute) as? String ?? ""
            walk(top, path: [title], into: &items, left: &left, depth: 0)
        }
        let node = AXNode(id: "", role: "AXMenuBar", title: "Menu bar", frame: [0, 0, 0, 0],
                          enabled: true, focused: false, children: [])
        return AXTree.Built(element: barElement, node: node, children: items)
    }

    private static func walk(_ element: AXUIElement, path: [String], into items: inout [AXTree.Built],
                             left: inout Int, depth: Int) {
        guard depth < 4 else { return }
        for menu in (AXTree.copy(element, kAXChildrenAttribute) as? [AXUIElement]) ?? [] {
            for item in (AXTree.copy(menu, kAXChildrenAttribute) as? [AXUIElement]) ?? [] {
                guard left > 0 else { return }
                let a = AXTree.values(of: item)
                guard let title = a[kAXTitleAttribute] as? String, !title.isEmpty else { continue }   // separators
                let hasSubmenu = !((a[kAXChildrenAttribute] as? [AXUIElement]) ?? []).isEmpty
                if hasSubmenu {
                    walk(item, path: path + [title], into: &items, left: &left, depth: depth + 1)
                    continue
                }
                var node = AXNode(id: "", role: "AXMenuItem", title: title, frame: [0, 0, 0, 0],
                                  enabled: a[kAXEnabledAttribute] as? Bool ?? true, focused: false, children: [])
                node.kind = "menuitem"
                node.label = title
                node.context = path.joined(separator: " › ")
                node.identifier = a["AXIdentifier"] as? String
                node.checked = (a[kAXMenuItemMarkCharAttribute] as? String).map { !$0.isEmpty }
                node.shortcut = shortcutOf(a)
                node.actions = ["press"]
                items.append(AXTree.Built(element: item, node: node, children: []))
                left -= 1
            }
        }
    }

    private static func shortcutOf(_ a: [String: Any]) -> String? {
        guard let char = a[kAXMenuItemCmdCharAttribute] as? String, !char.isEmpty else { return nil }
        let mods = (a[kAXMenuItemCmdModifiersAttribute] as? NSNumber)?.intValue ?? 0
        var parts: [String] = []
        if mods & 4 != 0 { parts.append("ctrl") }
        if mods & 2 != 0 { parts.append("opt") }
        if mods & 1 != 0 { parts.append("shift") }
        if mods & 8 == 0 { parts.append("cmd") }
        return (parts + [char.lowercased()]).joined(separator: "+")
    }

    /// Press a menu item by path ("Format › Font › Bold" or ["Format", "Font", "Bold"]).
    static func press(app: AXUIElement, path: [String]) -> Bool {
        guard !path.isEmpty, let bar = AXTree.copy(app, kAXMenuBarAttribute) else { return false }
        var current = bar as! AXUIElement
        for (i, name) in path.enumerated() {
            let want = name.lowercased().trimmingCharacters(in: .whitespaces)
            var candidates = (AXTree.copy(current, kAXChildrenAttribute) as? [AXUIElement]) ?? []
            // menu bar item -> its AXMenu -> items
            if i > 0 { candidates = candidates.flatMap { (AXTree.copy($0, kAXChildrenAttribute) as? [AXUIElement]) ?? [$0] } }
            func title(_ e: AXUIElement) -> String { (AXTree.copy(e, kAXTitleAttribute) as? String ?? "").lowercased() }
            guard let next = candidates.first(where: { title($0) == want })
                    ?? candidates.first(where: { title($0).hasPrefix(want) }) else { return false }
            if i == path.count - 1 {
                return AXUIElementPerformAction(next, kAXPressAction as CFString) == .success
            }
            current = next
        }
        return false
    }
}

// MARK: - Snapshot cache

/// Per-app cache of built windows. An AXObserver marks a window dirty when anything inside it
/// changes; clean windows are re-emitted without walking the app again.
nonisolated final class SnapshotCache: @unchecked Sendable {
    static let shared = SnapshotCache()

    private struct Entry {
        let window: AXUIElement
        let built: AXTree.Built
        var dirty: Bool
        let at: Date
    }

    private let lock = NSLock()
    private var entries: [pid_t: [Entry]] = [:]
    private var observers: [pid_t: AXObserver] = [:]
    /// Even without notifications, re-read anything older than this.
    private let maxAge: TimeInterval = 2.0

    func window(_ window: AXUIElement, pid: pid_t, build: () -> AXTree.Built?) -> AXTree.Built? {
        observe(pid)
        let hit: AXTree.Built? = lock.withLock {
            guard let e = entries[pid]?.first(where: { CFEqual($0.window, window) }),
                  !e.dirty, Date().timeIntervalSince(e.at) < maxAge else { return nil }
            return e.built
        }
        if let hit { return hit }
        guard let built = build() else { return nil }
        lock.withLock {
            var list = entries[pid] ?? []
            list.removeAll { CFEqual($0.window, window) }
            list.append(Entry(window: window, built: built, dirty: false, at: Date()))
            entries[pid] = list
        }
        return built
    }

    func forget(except windows: [AXUIElement], pid: pid_t) {
        lock.withLock {
            entries[pid]?.removeAll { e in !windows.contains { CFEqual($0, e.window) } }
        }
    }

    /// After we act on an app, nothing cached for it can be trusted (Electron rarely notifies).
    func invalidateAll() {
        lock.withLock { entries.removeAll() }
    }

    func invalidate(pid: pid_t) {
        lock.withLock {
            guard var list = entries[pid] else { return }
            for i in list.indices { list[i].dirty = true }
            entries[pid] = list
        }
    }

    private static let notifications = [
        kAXValueChangedNotification, kAXUIElementDestroyedNotification, kAXCreatedNotification,
        kAXFocusedUIElementChangedNotification, kAXTitleChangedNotification, kAXLayoutChangedNotification,
        kAXSelectedChildrenChangedNotification, kAXSelectedRowsChangedNotification, kAXWindowCreatedNotification,
        kAXSheetCreatedNotification, kAXRowCountChangedNotification, kAXMenuOpenedNotification,
    ]

    private func observe(_ pid: pid_t) {
        let needed = lock.withLock { observers[pid] == nil }
        guard needed else { return }
        var observer: AXObserver?
        let callback: AXObserverCallback = { _, _, _, refcon in
            guard let refcon else { return }
            let pid = pid_t(Int(bitPattern: refcon))
            SnapshotCache.shared.invalidate(pid: pid)
        }
        guard AXObserverCreate(pid, callback, &observer) == .success, let observer else { return }
        let app = AXUIElementCreateApplication(pid)
        let refcon = UnsafeMutableRawPointer(bitPattern: Int(pid))
        for name in Self.notifications {
            AXObserverAddNotification(observer, app, name as CFString, refcon)
        }
        // notifications are delivered on the main run loop
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .defaultMode)
        lock.withLock { observers[pid] = observer }
    }
}

nonisolated extension String {
    func removingPrefix(_ prefix: String) -> String {
        hasPrefix(prefix) ? String(dropFirst(prefix.count)) : self
    }
}
