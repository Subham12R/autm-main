import Foundation
import Observation

struct TodoItem: Codable, Identifiable, Equatable {
    var id = UUID()
    var text: String
    var done = false
    var starred = false
    var created = Date()
}

/// A quick list for the task at hand, kept in Application Support/Autm/todos.json.
@Observable
final class TodoStore {
    private(set) var items: [TodoItem] = []
    @ObservationIgnored private let url: URL

    /// Starred first, then newest; finished ones sink to the bottom.
    var sorted: [TodoItem] {
        items.sorted {
            if $0.done != $1.done { return !$0.done }
            if $0.starred != $1.starred { return $0.starred }
            return $0.created > $1.created
        }
    }
    var open: [TodoItem] { sorted.filter { !$0.done } }

    init(url: URL = AppFiles.url("todos.json")) {
        self.url = url
        if let data = try? Data(contentsOf: url),
           let saved = try? JSONDecoder().decode([TodoItem].self, from: data) {
            items = saved
        }
    }

    @discardableResult
    func add(_ text: String) -> TodoItem? {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        let item = TodoItem(text: text)
        items.append(item)
        save()
        return item
    }

    func toggleDone(_ id: UUID) { update(id) { $0.done.toggle() } }
    func toggleStar(_ id: UUID) { update(id) { $0.starred.toggle() } }

    func remove(_ id: UUID) {
        items.removeAll { $0.id == id }
        save()
    }

    /// The open item whose text best matches what was said.
    func match(_ text: String) -> TodoItem? {
        let needle = text.lowercased().trimmingCharacters(in: .whitespaces)
        guard !needle.isEmpty else { return nil }
        return items.first { !$0.done && $0.text.lowercased().contains(needle) }
            ?? items.first { !$0.done && needle.contains($0.text.lowercased()) }
    }

    /// Clef: "star the slides to-do". Stars it (never un-stars by voice).
    func star(matching text: String) -> TodoItem? {
        guard let item = match(text) else { return nil }
        if !item.starred { toggleStar(item.id) }
        return item
    }

    func remove(matching text: String) -> TodoItem? {
        guard let item = match(text) ?? items.first(where: { $0.text.lowercased().contains(text.lowercased()) })
        else { return nil }
        remove(item.id)
        return item
    }

    /// Mark the first open item whose text contains `text` done (Clef: "tick off milk").
    func complete(matching text: String) -> TodoItem? {
        let needle = text.lowercased()
        guard let i = items.firstIndex(where: { !$0.done && $0.text.lowercased().contains(needle) }) else { return nil }
        items[i].done = true
        save()
        return items[i]
    }

    var summary: String {
        let open = self.open
        switch open.count {
        case 0: return "Your to-do list is clear"
        case 1: return "One to-do: \(open[0].text)"
        default: return "\(open.count) to-dos, starting with \(open[0].text)"
        }
    }

    private func update(_ id: UUID, _ change: (inout TodoItem) -> Void) {
        guard let i = items.firstIndex(where: { $0.id == id }) else { return }
        change(&items[i])
        save()
    }

    private func save() {
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONEncoder().encode(items).write(to: url, options: .atomic)
        } catch {
            NSLog("todos: save failed: \(error)")
        }
    }
}

enum AppFiles {
    /// A file in ~/Library/Application Support/Autm (the backend's data folder too).
    static func url(_ name: String) -> URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Autm", isDirectory: true)
            .appendingPathComponent(name)
    }
}
