import AppKit
import ApplicationServices

/// Reads an app's Accessibility tree into protocol `AXNode`s (spec 9). AX calls block, so
/// this runs off the main actor.
nonisolated enum AXTree {
    enum Failure: Error {
        case notTrusted, appNotFound
    }

    private static let attributes: [String] = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXTitleAttribute, kAXDescriptionAttribute,
        kAXPlaceholderValueAttribute, kAXHelpAttribute, kAXValueAttribute, kAXPositionAttribute,
        kAXSizeAttribute, kAXEnabledAttribute, kAXFocusedAttribute, kAXChildrenAttribute,
    ]

    /// `app` is "frontmost" or a bundle id.
    static func snapshot(app: String, maxDepth: Int, maxNodes: Int) throws -> (bundleID: String, nodes: [AXNode]) {
        guard AXIsProcessTrusted() else { throw Failure.notTrusted }
        guard let running = runningApp(app) else { throw Failure.appNotFound }

        let root = AXUIElementCreateApplication(running.processIdentifier)
        AXUIElementSetMessagingTimeout(root, 1.0)        // a hung app must not stall us

        var registry: [String: AXUIElement] = [:]
        var budget = max(1, maxNodes)
        var nextID = 0

        func build(_ element: AXUIElement, depth: Int) -> AXNode? {
            guard budget > 0 else { return nil }
            budget -= 1
            let a = values(of: element)
            let id = "n\(nextID)"
            nextID += 1
            registry[id] = element

            let role = a[kAXRoleAttribute] as? String ?? "AXUnknown"
            let secure = (a[kAXSubroleAttribute] as? String) == kAXSecureTextFieldSubrole
            var children: [AXNode] = []
            if depth < maxDepth, let kids = a[kAXChildrenAttribute] as? [AXUIElement] {
                for kid in kids {
                    guard let node = build(kid, depth: depth + 1) else { break }
                    children.append(node)
                }
            }
            return AXNode(id: id,
                          role: role,
                          title: label(a),
                          value: secure ? nil : stringValue(a[kAXValueAttribute]),   // never read secure fields
                          frame: frame(a),
                          enabled: a[kAXEnabledAttribute] as? Bool ?? true,
                          focused: a[kAXFocusedAttribute] as? Bool ?? false,
                          children: children)
        }

        // windows only (focused first); the menu bar is huge and rarely what the agent wants
        var windows = (copy(root, kAXWindowsAttribute) as? [AXUIElement]) ?? []
        if let focused = copy(root, kAXFocusedWindowAttribute) {
            let f = focused as! AXUIElement
            windows.removeAll { CFEqual($0, f) }
            windows.insert(f, at: 0)
        }
        var nodes: [AXNode] = []
        for window in windows {
            guard let node = build(window, depth: 1) else { break }
            nodes.append(node)
        }
        NodeRegistry.shared.replace(with: registry)
        return (running.bundleIdentifier ?? app, nodes)
    }

    static func runningApp(_ app: String) -> NSRunningApplication? {
        if app == "frontmost" { return NSWorkspace.shared.frontmostApplication }
        return NSRunningApplication.runningApplications(withBundleIdentifier: app).first
    }

    // MARK: Attribute helpers

    private static func values(of element: AXUIElement) -> [String: Any] {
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

    private static func label(_ a: [String: Any]) -> String? {
        for key in [kAXTitleAttribute, kAXDescriptionAttribute, kAXPlaceholderValueAttribute, kAXHelpAttribute] {
            if let s = a[key] as? String, !s.isEmpty { return String(s.prefix(200)) }
        }
        return nil
    }

    private static func stringValue(_ v: Any?) -> String? {
        switch v {
        case let s as String: return s.isEmpty ? nil : String(s.prefix(200))
        case let n as NSNumber: return n.stringValue
        default: return nil
        }
    }

    private static func frame(_ a: [String: Any]) -> [Double] {
        var point = CGPoint.zero
        var size = CGSize.zero
        if let p = a[kAXPositionAttribute] { AXValueGetValue(p as! AXValue, .cgPoint, &point) }
        if let s = a[kAXSizeAttribute] { AXValueGetValue(s as! AXValue, .cgSize, &size) }
        return [point.x, point.y, size.width, size.height].map { (Double($0) * 10).rounded() / 10 }
    }

    /// Center of an element in global top-left coordinates (CGEvent space).
    static func center(of element: AXUIElement) -> CGPoint? {
        guard let p = copy(element, kAXPositionAttribute), let s = copy(element, kAXSizeAttribute) else { return nil }
        var point = CGPoint.zero
        var size = CGSize.zero
        AXValueGetValue(p as! AXValue, .cgPoint, &point)
        AXValueGetValue(s as! AXValue, .cgSize, &size)
        return CGPoint(x: point.x + size.width / 2, y: point.y + size.height / 2)
    }
}
