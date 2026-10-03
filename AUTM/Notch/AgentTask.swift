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
}
