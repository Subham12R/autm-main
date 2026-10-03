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

    @ObservationIgnored var onChange: (() -> Void)?

    private static let wakeKey = "AUTMWakeWord"

    init() {
        wakeWordEnabled = UserDefaults.standard.bool(forKey: Self.wakeKey)
    }
}
