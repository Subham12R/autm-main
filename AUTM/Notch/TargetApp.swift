import AppKit

/// App the agent is working in. Python only sends a bundle ID; name and icon are resolved here.
struct TargetApp {
    let bundleID: String
    let name: String
    let icon: NSImage

    static func resolve(bundleID: String) -> TargetApp? {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else { return nil }
        let name = FileManager.default.displayName(atPath: url.path)
        return TargetApp(bundleID: bundleID,
                         name: name.hasSuffix(".app") ? String(name.dropLast(4)) : name,
                         icon: NSWorkspace.shared.icon(forFile: url.path))
    }

    /// Fallback when the backend doesn't name an app.
    static func frontmost() -> TargetApp? {
        guard let id = NSWorkspace.shared.frontmostApplication?.bundleIdentifier else { return nil }
        return resolve(bundleID: id)
    }
}
