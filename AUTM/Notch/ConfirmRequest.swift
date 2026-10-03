import Foundation

/// A step waiting for your Approve / Deny (spec 11).
struct ConfirmRequest: Identifiable {
    let id = UUID()
    let prompt: String
    let detail: String?
    let risk: ConfirmRisk
    /// Called once with the answer.
    let resolve: (Bool) -> Void
}
