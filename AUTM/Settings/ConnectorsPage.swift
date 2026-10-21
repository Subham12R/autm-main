import SwiftUI

/// Settings › Connectors: Gmail, Outlook and Slack through one Composio key (each app signs in once in
/// your browser), Apple Mail on this Mac, Discord on screen. Anything that sends asks first in the notch.
struct ConnectorsPage: View {
    @Bindable var model: SettingsModel

    var body: some View {
        let rows = model.info?.connectors ?? []
        GlassSection(title: "Your apps",
                     footer: "Connected apps answer first: \u{201C}check my mail\u{201D} reads Gmail instead of opening it. Sending, replying, archiving and marking read always show you what happens and wait for Approve. Only what the request needs goes to the app, never a screenshot.") {
            ComposioKeyBox(onChange: changed)
            RowDivider()
            if rows.isEmpty { WaitingRow() }
            ForEach(Array(rows.enumerated()), id: \.element.slug) { i, c in
                if i > 0 { RowDivider() }
                ConnectorRow(info: c, busy: model.busy,
                             perform: { model.perform($0, name: c.slug) },
                             refresh: { model.refresh() })
            }
        }
        GlassSection(title: "Try saying") {
            ForEach(Array(Self.examples.enumerated()), id: \.offset) { i, e in
                if i > 0 { RowDivider() }
                HStack(spacing: 10) {
                    Image(systemName: "quote.opening").font(.system(size: 11, weight: .bold)).foregroundStyle(Glass.faint)
                        .frame(width: 18)
                    Text(e).font(.system(size: 13)).foregroundStyle(Glass.text)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            }
        }
        .onAppear { model.refresh() }
    }

    static let examples = [
        "Check my email and tell me if anything is urgent",
        "Mark them all as read",
        "Reply to Priya saying I'll send it tonight",
        "Message #general on Slack saying standup moved to 11",
    ]

    private func changed() {
        ModelSettings.shared.onChange?()
        // the backend has the new key once the config lands; ask for fresh statuses after that
        Task { try? await Task.sleep(for: .milliseconds(400)); model.refresh() }
    }

    static func symbol(_ slug: String) -> String { ConnectorIcon.symbol(slug) }
}
