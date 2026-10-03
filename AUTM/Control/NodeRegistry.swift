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

    func element(_ id: String) -> AXUIElement? {
        lock.withLock { elements[id] }
    }
}
