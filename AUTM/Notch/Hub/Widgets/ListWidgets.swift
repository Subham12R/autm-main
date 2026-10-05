import SwiftUI

/// Reminders: check things off without opening another app.
struct RemindersWidget: View {
    let store: CalendarStore
    @State private var draft = ""

    var body: some View {
        if store.reminderAccess != .granted {
            HubEmpty(symbol: "checklist.unchecked",
                     text: store.reminderAccess == .denied
                        ? "Reminders access is off. Turn it on in System Settings › Privacy"
                        : "Check off reminders right from the notch",
                     button: store.reminderAccess == .denied ? nil : "Allow Reminders") {
                Task { await store.requestReminders() }
            }
        } else {
            VStack(spacing: 8) {
                HubField(placeholder: "New reminder", text: $draft) {
                    if store.addReminder(draft.trimmingCharacters(in: .whitespaces)) { draft = "" }
                }
                if store.reminders.isEmpty {
                    HubEmpty(symbol: "checkmark.circle", text: "All done")
                }
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(spacing: 0) {
                        ForEach(store.reminders) { r in
                            HStack(spacing: 10) {
                                CheckCircle(done: false, color: r.color) {
                                    withAnimation(Theme.textSwap) { store.complete(r.id) }
                                }
                                Text(r.title)
                                    .font(.system(size: 13, weight: .medium))
                                    .foregroundStyle(Glass.text)
                                    .lineLimit(1)
                                Spacer()
                                if let due = r.due {
                                    Text(due.formatted(.relative(presentation: .named)))
                                        .font(.system(size: 11, weight: .medium))
                                        .foregroundStyle(due < .now ? Glass.rose : Glass.faint)
                                }
                            }
                            .padding(.horizontal, 4)
                            .frame(height: 28)
                        }
                    }
                }
            }
        }
    }
}

/// To-Dos: a quick list for the task at hand. Star what matters.
struct TodosWidget: View {
    let store: TodoStore
    @State private var draft = ""

    var body: some View {
        VStack(spacing: 8) {
            HubField(placeholder: "New to-do", text: $draft) {
                if store.add(draft) != nil { draft = "" }
            }
            if store.items.isEmpty {
                HubEmpty(symbol: "checklist", text: "Nothing to do. Nice.")
            }
            ScrollView(.vertical, showsIndicators: false) {
                VStack(spacing: 0) {
                    ForEach(store.sorted) { t in
                        TodoRow(item: t, store: store)
                    }
                }
            }
        }
        .animation(Theme.textSwap, value: store.items)
    }
}

private struct TodoRow: View {
    let item: TodoItem
    let store: TodoStore
    @State private var hovering = false

    var body: some View {
        HStack(spacing: 10) {
            CheckCircle(done: item.done) { store.toggleDone(item.id) }
            Text(item.text)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(item.done ? Glass.faint : Glass.text)
                .strikethrough(item.done, color: Glass.faint)
                .lineLimit(1)
            Spacer()
            HubIconButton(symbol: item.starred ? "star.fill" : "star", size: 10.5,
                          tint: item.starred ? Glass.amber : Glass.text) { store.toggleStar(item.id) }
                .opacity(item.starred || hovering ? 1 : 0.5)
            HubIconButton(symbol: "xmark", size: 9.5) { store.remove(item.id) }
                .opacity(hovering ? 1 : 0.4)
        }
        .padding(.horizontal, 4)
        .frame(height: 28)
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
    }
}

/// Tasks: to-dos (yours, on this Mac) beside Reminders (synced), one tab.
struct TasksWidget: View {
    let todos: TodoStore
    let calendar: CalendarStore

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            column("To-Dos", symbol: "checklist", count: todos.open.count) { TodosWidget(store: todos) }
            Rectangle().fill(Glass.hairline).frame(width: 1).padding(.horizontal, 14)
            column("Reminders", symbol: "bell", count: calendar.reminders.count) { RemindersWidget(store: calendar) }
        }
    }

    private func column<C: View>(_ title: String, symbol: String, count: Int, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                HubLabel(text: title, symbol: symbol)
                if count > 0 {
                    Text("\(count)")
                        .font(.system(size: 10.5, weight: .bold).monospacedDigit())
                        .foregroundStyle(Glass.text.opacity(0.8))
                        .padding(.horizontal, 6)
                        .frame(height: 16)
                        .background(Capsule().fill(.white.opacity(0.1)))
                }
            }
            content()
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}
