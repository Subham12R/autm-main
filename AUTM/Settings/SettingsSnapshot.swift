#if DEBUG
import SwiftUI

/// Debug: renders each Settings page to a PNG with ImageRenderer, for design review without
/// capturing the screen. The behind-window blur can't be rendered offscreen, so a dark backdrop
/// stands in for it.
enum SettingsSnapshot {
    @discardableResult
    static func render(model: SettingsModel, voice: VoiceSettings, hub: HubSettings, to dir: URL,
                       prefix: String = "settings") -> [String] {
        var names: [String] = []
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let saved = UserDefaults.standard.string(forKey: "AUTMSettingsPage")
        for page in SettingsView.Page.allCases {
            UserDefaults.standard.set(page.rawValue, forKey: "AUTMSettingsPage")
            let view = SettingsView(model: model, voice: voice, hub: hub)
                .environment(\.settingsSnapshot, true)
                .frame(width: 820, height: 640)
                .background(LinearGradient(colors: [Color(white: 0.16), Color(white: 0.09)],
                                           startPoint: .topLeading, endPoint: .bottomTrailing))
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            let renderer = ImageRenderer(content: view)
            renderer.scale = 2
            if let image = renderer.nsImage, let tiff = image.tiffRepresentation,
               let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) {
                try? png.write(to: dir.appendingPathComponent("\(prefix)-\(page.rawValue).png"))
                names.append("\(prefix)-\(page.rawValue)")
            }
        }
        UserDefaults.standard.set(saved, forKey: "AUTMSettingsPage")
        // the robot's customizer in full (it sits below the fold on Appearance)
        let mascot = GlassSection(title: "The mascot") { RobotPicker() }
            .environment(\.settingsSnapshot, true)
            .environment(\.colorScheme, .dark)
            .padding(24)
            .frame(width: 560)
            .background(LinearGradient(colors: [Color(white: 0.16), Color(white: 0.09)], startPoint: .topLeading, endPoint: .bottomTrailing))
        let renderer = ImageRenderer(content: mascot)
        renderer.scale = 2
        if let image = renderer.nsImage, let tiff = image.tiffRepresentation,
           let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) {
            try? png.write(to: dir.appendingPathComponent("\(prefix)-mascot.png"))
            names.append("\(prefix)-mascot")
        }
        return names
    }
}
#endif
