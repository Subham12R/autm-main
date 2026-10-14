import ApplicationServices
import Foundation

/// Node ids from the latest `tree` response -> live AX elements, so `act {node_id}` can find them.
/// Ids are only valid until the next `get_tree` (spec 9).
nonisolated final class NodeRegistry: @unchecked Sendable {
    static let shared = NodeRegistry()

    private let lock = NSLock()
    private var elements: [String: AXUIElement] = [:]

    func replace(with elements: [String: AXUIElement]) {
        lock.withLock { self.elements = elements }
    }

    /// Swap in one snapshot's elements whose ids all start with `prefix`, keeping everyone else's.
    /// The Dock is read next to the frontmost app every Autopilot turn; replacing the whole registry
    /// made the app's elements unclickable by id right after.
    func replace(prefix: String, with elements: [String: AXUIElement]) {
        lock.withLock {
            self.elements = self.elements.filter { !$0.key.hasPrefix(prefix) }
            self.elements.merge(elements) { _, new in new }
        }
    }

    func element(_ id: String) -> AXUIElement? {
        lock.withLock { elements[id] }
    }
}
