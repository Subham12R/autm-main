import SwiftUI

/// Settings › Connectors: Gmail, Outlook and Slack through one Composio key (each app signs in once in
/// your browser), Apple Mail on this Mac, Discord on screen. Sending always asks first in the notch.
struct ConnectorsPage: View {
    @Bindable var model: SettingsModel
    @State private var key = ""

    var body: some View {
        let hasKey = Secrets.has(ModelSettings.composioAccount)
        GlassSection(title: "Composio",
                     footer: "One key for Gmail, Outlook and Slack. Get it free at composio.dev › Settings › API Keys. Only what a request needs (who, subject, the text you approved) goes to the app; never a screenshot.") {
            GlassRow(title: "API key", detail: hasKey ? "Saved in your Keychain" : "Kept in your Keychain, never in files or logs",
                     symbol: "key.fill") {
                HStack(spacing: 6) {
                    SecureField("Paste your key", text: $key).textFieldStyle(.roundedBorder).frame(width: 200)
                        .onSubmit(save)
                    Button("Save", action: save).buttonStyle(.rich(.zinc, size: .small)).disabled(key.isEmpty)
                    if hasKey {
                        Button("Remove") { Secrets.set(ModelSettings.composioAccount, nil); changed() }
                            .buttonStyle(.rich(.rose, size: .small))
                    }
                }
            }
        }
        let rows = model.info?.connectors ?? []
        GlassSection(title: "Apps",
                     footer: "Say \u{201C}check my mail\u{201D}, \u{201C}email Priya that the report is ready\u{201D} or \u{201C}message #general on Slack saying standup moved\u{201D}. Anything that sends shows you exactly what goes out first.") {
            if rows.isEmpty { WaitingRow() }
            ForEach(Array(rows.enumerated()), id: \.element.slug) { i, c in
                if i > 0 { RowDivider() }
                GlassRow(title: c.name, detail: c.detail, symbol: Self.symbol(c.slug)) { trailing(c) }
            }
        }
        .onAppear { model.refresh() }
    }

    @ViewBuilder private func trailing(_ c: ConnectorInfo) -> some View {
        switch c.status {
        case "connected":
            HStack(spacing: 8) {
                StatusChip(text: "Connected", color: Glass.accent, dot: true)
                Button("Disconnect") { model.perform(.disconnectApp, name: c.slug) }
                    .buttonStyle(.rich(.zinc, size: .small)).disabled(model.busy)
            }
        case "connecting":
            HStack(spacing: 8) {
                StatusChip(text: "Finishing sign-in…", color: .orange, dot: true)
                Button("Check") { model.refresh() }.buttonStyle(.rich(.zinc, size: .small))
            }
        case "off":
            Button("Connect") { model.perform(.connectApp, name: c.slug) }
                .buttonStyle(.rich(.emerald, size: .small)).disabled(model.busy)
        case "needs_key":
            StatusChip(text: "Needs a key")
        case "on_mac":
            StatusChip(text: "On this Mac", color: Glass.accent, dot: true)
        default:
            StatusChip(text: "On screen")
        }
    }

    private func save() {
        guard !key.isEmpty else { return }
        Secrets.set(ModelSettings.composioAccount, key.trimmingCharacters(in: .whitespacesAndNewlines))
        key = ""
        changed()
    }

    private func changed() {
        ModelSettings.shared.onChange?()
        // the backend has the new key once the config lands; ask for fresh statuses after that
        Task { try? await Task.sleep(for: .milliseconds(400)); model.refresh() }
    }

    static func symbol(_ slug: String) -> String {
        switch slug {
        case "gmail", "outlook": "envelope.fill"
        case "apple_mail": "tray.full.fill"
        case "slack": "number"
        case "discord": "bubble.left.and.bubble.right.fill"
        default: "link"
        }
    }
}
