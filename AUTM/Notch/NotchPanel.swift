import AppKit

final class NotchPanel: NSPanel {
    /// Only while the hub is open and idle may the panel take the keyboard (a to-do field, Ask Autm),
    /// and only when you click into a text field (`becomesKeyOnlyIfNeeded`). Never while a task runs:
    /// the agent's typing must land in the app it's working in, not here.
    var allowsKey: () -> Bool = { false }

    override var canBecomeKey: Bool { allowsKey() }
    override var canBecomeMain: Bool { false }
}
