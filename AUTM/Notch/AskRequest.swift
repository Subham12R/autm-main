import Foundation

/// A question from the agent (e.g. "Which playlist?"), answered by voice or a suggestion.
struct AskRequest: Identifiable {
    let id = UUID()
    let question: String
    let suggestions: [String]
    /// Called once with the answer ("" = cancelled).
    let resolve: (String, TaskSource) -> Void
}
