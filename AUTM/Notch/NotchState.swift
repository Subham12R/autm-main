import SwiftUI
import Observation

@Observable
final class NotchState {
    var hovering = false
    var pinned = false                                   // timed "peek" from TaskFeed
    /// False until onboarding is finished: the notch stays hidden and inert.
    var revealed = false
    var expanded: Bool { revealed && (hovering || pinned) }
    var collapsedSize = CGSize(width: 272, height: 32)   // set from the real notch at launch
    var hasHardwareNotch = false

    /// Before the reveal: exactly the hardware notch (invisible), or the pill itself on
    /// screens without one (it's slid up out of view instead).
    var hiddenSize: CGSize {
        hasHardwareNotch
            ? CGSize(width: collapsedSize.width - 2 * Theme.wing, height: collapsedSize.height)
            : collapsedSize
    }
    var agent = AgentStyle.all[0]
    var task: AgentTask?
    var backendConnected = false                         // false -> mascot sleeps
    var blobOverride: BlobState?                         // set by `ui_state`
    var statusLabel: String?                             // `ui_state.label`, shown when there's no task

    var isWorking: Bool {
        if case .working = task?.phase { return true }
        return false
    }

    /// Mascot expression: asleep without a backend, else an explicit `ui_state`, else the task phase.
    var blob: BlobState {
        if !backendConnected { return .sleep }
        if let blobOverride { return blobOverride }
        switch task?.phase {
        case nil: return .idle
        case .working: return .thinking
        case .done: return .done
        case .failed: return .alert
        }
    }

    static let idleVerbs = [
        "Chilling on the beach", "Sipping a coconut", "Napping in a hammock",
        "Watching the waves", "Building sandcastles", "Catching some sun",
        "Surfing the idle", "Counting seashells",
    ]

    /// Big line: what's happening right now. Idle phrases rotate every `period` seconds.
    func headline(at date: Date, period: TimeInterval = 6) -> String {
        switch task?.phase {
        case .working: return task?.activity ?? "Thinking"
        case .done(let summary): return summary ?? "Done"
        case .failed(let message): return message ?? "Failed"
        case nil:
            if let statusLabel { return statusLabel }
            let i = Int(date.timeIntervalSinceReferenceDate / period) % Self.idleVerbs.count
            return Self.idleVerbs[i]
        }
    }

    /// Small line under the headline: the task itself, plus the outcome once finished.
    var subtitle: String? {
        guard let task else { return nil }
        switch task.phase {
        case .working: return task.label
        case .done: return "Done · \(task.label)"
        case .failed: return "Failed · \(task.label)"
        }
    }
}
