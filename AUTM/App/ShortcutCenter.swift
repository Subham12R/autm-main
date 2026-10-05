import AppKit

/// The shortcuts that aren't talking or stopping: open the notch, the teleprompter, record a skill,
/// Ask Autm. Each is unset unless you give it keys in Settings › Shortcuts (open the notch: ⌥⇧Space).
@MainActor
final class ShortcutCenter {
    private let state: NotchState
    private let hub: HubModel
    private var keys: [ShortcutAction: Hotkey] = [:]

    init(state: NotchState, hub: HubModel) {
        self.state = state
        self.hub = hub
    }

    func start() {
        bind(.openNotch) { [state] in
            state.hubPinned.toggle()
            state.hubShown = state.hubPinned
        }
        bind(.teleprompter) { [state, hub] in
            state.tab = .prompter
            state.hubShown = true
            hub.prompter.toggle()
        }
        bind(.recordSkill) { [hub] in
            hub.learning ? hub.finishLearning() : hub.startLearning(name: "")
        }
        bind(.askAutm) { [state] in
            state.tab = .ask
            state.hubPinned = true
            state.hubShown = true
        }
    }

    private func bind(_ action: ShortcutAction, _ run: @escaping () -> Void) {
        let key = Hotkey()
        key.onDown = run
        keys[action] = key
        HotkeySettings.shared.bind(key, to: action)
    }
}
