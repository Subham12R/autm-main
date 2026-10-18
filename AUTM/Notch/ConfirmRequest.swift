import Foundation

/// A step waiting for your Approve / Deny (spec 11).
struct ConfirmRequest: Identifiable {
    let id = UUID()
    let prompt: String
    let detail: String?
    let risk: ConfirmRisk
    /// Called once with the answer.
    let resolve: (Bool) -> Void

    /// A message about to go out (an email, a Slack message): shown whole in a card under the
    /// prompt, so you approve exactly what's sent. Short one-line details stay under the prompt.
    var preview: String? {
        guard risk != .terminal, let detail, detail.contains("\n") || detail.count > 90 else { return nil }
        return detail
    }

    /// Lines the preview card takes (wrapped at about 58 characters, at most `maxPreviewLines`).
    var previewLines: Int {
        guard let preview else { return 0 }
        let lines = preview.split(separator: "\n", omittingEmptySubsequences: false)
            .reduce(0) { $0 + max(1, Int((Double($1.count) / 58).rounded(.up))) }
        return min(lines, Self.maxPreviewLines)
    }
    static let maxPreviewLines = 8
}
