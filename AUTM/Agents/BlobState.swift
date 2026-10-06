import Foundation

/// What the orb is expressing. Poses live in `BlobPoses`.
/// Raw values are the protocol's `BlobState` (protocol/messages.schema.json).
nonisolated enum BlobState: String, CaseIterable, Identifiable, Codable, Sendable {
    case idle, listening, speaking, thinking, wink, happy, done, alert, sleep

    var id: String { rawValue }

    /// One-shot states return to the prior steady state after this long (spec 5.3).
    var oneShotDuration: Double? {
        switch self {
        case .wink: 1.0
        case .happy: 1.6
        case .done: 1.4
        case .alert: 2.4
        default: nil
        }
    }

    /// Seconds to morph into this state from whatever was showing.
    var morph: Double {
        switch self {
        case .wink: 0.3
        case .thinking, .done: 0.4
        case .alert, .sleep: 0.55
        default: 0.45
        }
    }

    /// How much idle life (gaze wander) shows through.
    var wander: Double {
        switch self {
        case .sleep: 0.15
        case .thinking, .alert: 0
        case .listening, .speaking: 0.4
        default: 1
        }
    }

    /// Whether the highlight leans toward the mouse pointer (not while thinking, alarmed or asleep).
    var followsCursor: Bool {
        switch self {
        case .idle, .listening, .speaking, .wink, .happy, .done: true
        case .thinking, .alert, .sleep: false
        }
    }

    /// Resting states: only slow breathing and blinks, so the mascot can draw fewer frames.
    var calm: Bool { self == .idle || self == .sleep }

    var breathPeriod: Double { self == .sleep ? 3.0 : 3.4 }
    var breathDepth: Double { self == .sleep ? 0.03 : 0.006 }
}
