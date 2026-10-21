import AppKit
import SwiftUI

/// An app's own icon when it's installed (Mail, Slack, Discord, Outlook), else a colored tile in the
/// app's brand color with a plain symbol, so every row has a recognizable icon.
struct ConnectorIcon: View {
    let slug: String
    var size: CGFloat = 32

    var body: some View {
        if let icon = Self.installedIcon(slug) {
            Image(nsImage: icon).resizable().interpolation(.high).frame(width: size, height: size)
        } else {
            RoundedRectangle(cornerRadius: size * 0.24, style: .continuous)
                .fill(LinearGradient(colors: [Self.color(slug), Self.color(slug).blend(.black, 0.25)],
                                     startPoint: .top, endPoint: .bottom))
                .overlay {
                    Image(systemName: Self.symbol(slug))
                        .font(.system(size: size * 0.46, weight: .semibold))
                        .foregroundStyle(.white)
                }
                .frame(width: size, height: size)
        }
    }

    static let bundles: [String: [String]] = [
        "apple_mail": ["com.apple.mail"],
        "slack": ["com.tinyspeck.slackmacgap"],
        "discord": ["com.hnc.Discord"],
        "outlook": ["com.microsoft.Outlook"],
    ]

    static func installedIcon(_ slug: String) -> NSImage? {
        for id in bundles[slug] ?? [] {
            if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) {
                return NSWorkspace.shared.icon(forFile: url.path)
            }
        }
        return nil
    }

    static func color(_ slug: String) -> Color {
        switch slug {
        case "gmail": Color(red: 0.918, green: 0.263, blue: 0.208)        // Google red
        case "outlook": Color(red: 0.0, green: 0.471, blue: 0.831)        // Microsoft blue
        case "slack": Color(red: 0.290, green: 0.082, blue: 0.294)        // Slack aubergine
        case "discord": Color(red: 0.345, green: 0.396, blue: 0.949)      // blurple
        case "apple_mail": Color(red: 0.118, green: 0.533, blue: 0.957)
        default: Color(white: 0.35)
        }
    }

    static func symbol(_ slug: String) -> String {
        switch slug {
        case "gmail", "outlook", "apple_mail": "envelope.fill"
        case "slack": "number"
        case "discord": "bubble.left.and.bubble.right.fill"
        default: "link"
        }
    }
}

/// The Composio key, stacked so it never squeezes: a short line, then a full-width field and Save.
/// Once saved it folds to one line with Change and Remove.
struct ComposioKeyBox: View {
    var onChange: () -> Void
    @State private var key = ""
    @State private var editing = false

    var body: some View {
        let saved = Secrets.has(ModelSettings.composioAccount)
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                Image(systemName: saved ? "checkmark.seal.fill" : "key.fill")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(saved ? Glass.accent : Glass.muted)
                    .frame(width: 18)
                VStack(alignment: .leading, spacing: 2) {
                    Text(saved ? "Composio key saved" : "Add your Composio key")
                        .font(.system(size: 13.5, weight: .medium)).foregroundStyle(Glass.text)
                    Text(saved ? "In your Keychain. Connect apps below." : "Free at composio.dev. One key covers Gmail, Outlook and Slack.")
                        .font(.system(size: 11.5)).foregroundStyle(Glass.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 8)
                if saved && !editing {
                    Button("Change") { editing = true }.buttonStyle(.rich(.zinc, size: .small))
                    Button("Remove") { Secrets.set(ModelSettings.composioAccount, nil); onChange() }
                        .buttonStyle(.rich(.rose, size: .small))
                } else if !saved {
                    Link("Get a key", destination: URL(string: "https://platform.composio.dev")!)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(Glass.accent)
                }
            }
            if !saved || editing {
                HStack(spacing: 8) {
                    SecureField("Paste your key", text: $key)
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: .infinity)
                        .onSubmit(save)
                    Button("Save", action: save).buttonStyle(.rich(.emerald, size: .small)).disabled(key.isEmpty)
                    if editing {
                        Button("Cancel") { editing = false; key = "" }.buttonStyle(.rich(.zinc, size: .small))
                    }
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private func save() {
        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !k.isEmpty else { return }
        Secrets.set(ModelSettings.composioAccount, k)
        key = ""
        editing = false
        onChange()
    }
}

/// One app: its icon, what it does, whether it's connected, and the one button that matters.
struct ConnectorRow: View {
    let info: ConnectorInfo
    let busy: Bool
    var perform: (SettingsActionKind) -> Void
    var refresh: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            ConnectorIcon(slug: info.slug)
            VStack(alignment: .leading, spacing: 3) {
                Text(info.name).font(.system(size: 13.5, weight: .semibold)).foregroundStyle(Glass.text)
                if let d = info.detail, !d.isEmpty {
                    Text(d).font(.system(size: 11.5)).foregroundStyle(Glass.muted)
                        .lineLimit(2).fixedSize(horizontal: false, vertical: true)
                }
                status
            }
            Spacer(minLength: 10)
            action
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 11)
    }

    private var status: some View {
        let (text, color): (String, Color) = switch info.status {
        case "connected": ("Connected", Glass.accent)
        case "connecting": ("Finishing sign-in in your browser…", Glass.amber)
        case "on_mac": ("Ready on this Mac", Glass.accent)
        case "on_screen": ("Uses the app on screen", Glass.muted)
        case "needs_key": ("Needs the Composio key above", Glass.faint)
        default: ("Not connected", Glass.faint)
        }
        return HStack(spacing: 5) {
            Circle().fill(color).frame(width: 6, height: 6)
            Text(text).font(.system(size: 11, weight: .medium)).foregroundStyle(color == Glass.faint ? Glass.muted : Glass.text.opacity(0.8))
        }
        .padding(.top, 1)
    }

    @ViewBuilder private var action: some View {
        switch info.status {
        case "connected":
            Button("Disconnect") { perform(.disconnectApp) }
                .buttonStyle(.rich(.zinc, size: .small)).disabled(busy)
        case "connecting":
            Button("Check again", action: refresh).buttonStyle(.rich(.zinc, size: .small))
        case "off":
            Button("Connect") { perform(.connectApp) }
                .buttonStyle(.rich(.emerald, size: .small)).disabled(busy)
        default:
            EmptyView()
        }
    }
}
