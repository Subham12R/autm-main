import Foundation

/// The task currently shown in the notch.
struct AgentTask {
    enum Phase {
        case working
        case done(summary: String?)
        case failed(message: String?)
    }

    var label: String
    var app: TargetApp?
    var activity: String?
    var phase: Phase = .working
    /// Autopilot's checklist (multi-step tasks): what it did, what it's doing now.
    var steps: [TaskStep] = []
}

/// One line in Ask Autm.
struct ChatLine: Identifiable, Equatable {
    let id = UUID()
    let text: String
    let fromUser: Bool
    var pending = false               // "Thinking…", or an action that's still running
    var failed = false
    let at = Date()
}

/// A finished request, for the Ask Autm tab's history.
struct TaskRecord: Identifiable, Equatable {
    let id = UUID()
    let label: String
    let summary: String?
    let ok: Bool
    let at: Date
}
