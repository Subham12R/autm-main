// Live check (item 3): swiftc -O scripts/dock_switch_test.swift -o build/dock_switch_test && build/dock_switch_test
// Press Dock icons through accessibility (what Autm's AXTree + click(node) does) and check the app in front.
import AppKit
import ApplicationServices
func attr(_ e: AXUIElement, _ a: String) -> AnyObject? { var v: AnyObject?; AXUIElementCopyAttributeValue(e, a as CFString, &v); return v }
let original = NSWorkspace.shared.frontmostApplication
let dock = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock").first!
let root = AXUIElementCreateApplication(dock.processIdentifier)
let list = (attr(root, kAXChildrenAttribute) as! [AXUIElement]).first { attr($0, kAXRoleAttribute) as? String == "AXList" }!
var items: [String: AXUIElement] = [:]
for i in attr(list, kAXChildrenAttribute) as! [AXUIElement] {
    if let t = attr(i, kAXTitleAttribute) as? String, attr(i, "AXIsApplicationRunning") as? Bool == true { items[t] = i }
}
let targets = ["Finder", "WhatsApp", "Dia", "Ghostty"].filter { items[$0] != nil }
print("running in Dock:", targets)
var ok = 0, total = 0
let t0 = Date()
for round in 0..<3 {
    for name in targets {
        total += 1
        let t = Date()
        let err = AXUIElementPerformAction(items[name]!, kAXPressAction as CFString)
        var front = ""
        for _ in 0..<40 {                                   // up to 2 s for the switch
            front = (NSWorkspace.shared.frontmostApplication?.localizedName ?? "").filter { !$0.unicodeScalars.allSatisfy { $0.properties.generalCategory == .format } }
            if front == name { break }
            RunLoop.current.run(until: Date().addingTimeInterval(0.05))   // NSWorkspace updates on the run loop
        }
        let hit = front == name
        ok += hit ? 1 : 0
        print(String(format: "round %d  %-9@ press=%d  front=%@  %@  %.0f ms", round + 1, name as NSString, err.rawValue, front, hit ? "ok" : "MISS", Date().timeIntervalSince(t) * 1000))
    }
}
print("switched \(ok)/\(total) in \(String(format: "%.1f", Date().timeIntervalSince(t0))) s")
original?.activate()
