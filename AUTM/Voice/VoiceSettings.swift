import Foundation
import Observation

/// User voice preferences. `-AUTMWakeWord YES` on launch overrides the saved value.
@Observable
final class VoiceSettings {
    var wakeWordEnabled: Bool {
        didSet {
            UserDefaults.standard.set(wakeWordEnabled, forKey: Self.wakeKey)
            onChange?()
        }
    }

    /// Menu bar › Pause listening: no push-to-talk, no wake word, until resumed (not saved).
    var paused = false {
        didSet { onChange?() }
    }

    @ObservationIgnored var onChange: (() -> Void)?

    private static let wakeKey = "AUTMWakeWord"

    init() {
        wakeWordEnabled = UserDefaults.standard.bool(forKey: Self.wakeKey)
    }
}
