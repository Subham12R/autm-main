import EventKit
import Foundation
import Observation
import SwiftUI

struct CalEvent: Identifiable, Equatable {
    let id: String
    let title: String
    let start: Date
    let end: Date
    let allDay: Bool
    let color: Color
}

struct ReminderItem: Identifiable, Equatable {
    let id: String
    let title: String
    let due: Date?
    let color: Color
}

/// Calendar events and Reminders through EventKit. Asks for access only when you open the tab
/// (or ask Clef), never at launch.
@Observable
final class CalendarStore {
    enum Access: Equatable { case unknown, granted, denied }

    private(set) var eventAccess: Access = .unknown
    private(set) var reminderAccess: Access = .unknown

    /// Month shown in the grid (any date inside it).
    var month: Date = .now { didSet { loadMonth() } }
    var selectedDay: Date = Calendar.current.startOfDay(for: .now) { didSet { loadDay() } }
    private(set) var eventDays: Set<Int> = []          // day-of-month numbers with events in `month`
    private(set) var dayEvents: [CalEvent] = []        // events on `selectedDay`
    private(set) var todayEvents: [CalEvent] = []
    private(set) var reminders: [ReminderItem] = []

    #if DEBUG
    /// UI audit: today's events without touching the calendar.
    func debugSet(events: [CalEvent]) { todayEvents = events }
    #endif

    @ObservationIgnored private let store = EKEventStore()
    @ObservationIgnored private var observer: NSObjectProtocol?
    @ObservationIgnored private var cal: Calendar { .current }

    init() {
        eventAccess = Self.access(.event)
        reminderAccess = Self.access(.reminder)
        observer = NotificationCenter.default.addObserver(forName: .EKEventStoreChanged, object: store,
                                                          queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.reload() }
        }
        reload()
    }

    private static func access(_ type: EKEntityType) -> Access {
        switch EKEventStore.authorizationStatus(for: type) {
        case .fullAccess: .granted
        case .notDetermined: .unknown
        default: .denied
        }
    }

    func requestEvents() async {
        let ok = (try? await store.requestFullAccessToEvents()) ?? false
        eventAccess = ok ? .granted : .denied
        reload()
    }

    func requestReminders() async {
        let ok = (try? await store.requestFullAccessToReminders()) ?? false
        reminderAccess = ok ? .granted : .denied
        reload()
    }

    func reload() {
        loadMonth()
        loadDay()
        loadToday()
        loadReminders()
    }

    // MARK: events

    private func events(from start: Date, to end: Date) -> [EKEvent] {
        guard eventAccess == .granted else { return [] }
        let p = store.predicateForEvents(withStart: start, end: end, calendars: nil)
        return store.events(matching: p).sorted { $0.startDate < $1.startDate }
    }

    private func loadMonth() {
        guard let interval = cal.dateInterval(of: .month, for: month) else { return }
        eventDays = Set(events(from: interval.start, to: interval.end).flatMap { e -> [Int] in
            // multi-day events mark every day they cover inside this month
            var days: [Int] = []
            var d = max(cal.startOfDay(for: e.startDate), interval.start)
            let last = min(e.endDate.addingTimeInterval(-1), interval.end.addingTimeInterval(-1))
            while d <= last {
                days.append(cal.component(.day, from: d))
                d = cal.date(byAdding: .day, value: 1, to: d) ?? last.addingTimeInterval(1)
            }
            return days
        })
    }

    private func dayRange(_ day: Date) -> (Date, Date) {
        let start = cal.startOfDay(for: day)
        return (start, cal.date(byAdding: .day, value: 1, to: start) ?? start)
    }

    private func loadDay() {
        let (s, e) = dayRange(selectedDay)
        dayEvents = events(from: s, to: e).map(Self.event)
    }

    private func loadToday() {
        let (s, e) = dayRange(.now)
        todayEvents = events(from: s, to: e).map(Self.event)
    }

    private static func event(_ e: EKEvent) -> CalEvent {
        CalEvent(id: e.eventIdentifier ?? UUID().uuidString, title: e.title ?? "Untitled",
                 start: e.startDate, end: e.endDate, allDay: e.isAllDay,
                 color: Color(cgColor: e.calendar?.cgColor ?? CGColor(gray: 0.6, alpha: 1)))
    }

    /// The next timed event starting within `minutes` (live activity: "Standup in 6m").
    func upcoming(within minutes: Double, at now: Date = .now) -> CalEvent? {
        todayEvents.first { !$0.allDay && $0.start > now && $0.start.timeIntervalSince(now) <= minutes * 60 }
    }

    var nextToday: CalEvent? {
        let now = Date.now
        return todayEvents.first { !$0.allDay && $0.end > now } ?? todayEvents.first
    }

    var summary: String {
        guard eventAccess == .granted else { return "I need access to your calendar first" }
        let now = Date.now
        let left = todayEvents.filter { $0.allDay || $0.end > now }
        guard let next = left.first(where: { !$0.allDay && $0.start > now }) ?? left.first else {
            return "Nothing else on your calendar today"
        }
        let when = next.allDay ? "all day" : "at \(next.start.formatted(date: .omitted, time: .shortened))"
        let count = left.count == 1 ? "One event left today" : "\(left.count) events left today"
        return "\(count). Next: \(next.title) \(when)"
    }

    // MARK: reminders

    private func loadReminders() {
        guard reminderAccess == .granted else { reminders = []; return }
        let p = store.predicateForIncompleteReminders(withDueDateStarting: nil, ending: nil, calendars: nil)
        store.fetchReminders(matching: p) { [weak self] found in
            let items = (found ?? [])
                .map { r in
                    ReminderItem(id: r.calendarItemIdentifier, title: r.title ?? "",
                                 due: r.dueDateComponents?.date,
                                 color: Color(cgColor: r.calendar?.cgColor ?? CGColor(gray: 0.6, alpha: 1)))
                }
                .sorted { ($0.due ?? .distantFuture) < ($1.due ?? .distantFuture) }
            Task { @MainActor in self?.reminders = items }
        }
    }

    func complete(_ id: String) {
        guard let r = store.calendarItem(withIdentifier: id) as? EKReminder else { return }
        r.isCompleted = true
        try? store.save(r, commit: true)
        reminders.removeAll { $0.id == id }
    }

    @discardableResult
    func addReminder(_ title: String, due: Date? = nil) -> Bool {
        guard reminderAccess == .granted, let list = store.defaultCalendarForNewReminders() else { return false }
        let r = EKReminder(eventStore: store)
        r.title = title
        r.calendar = list
        if let due {
            r.dueDateComponents = cal.dateComponents([.year, .month, .day, .hour, .minute], from: due)
            r.addAlarm(EKAlarm(absoluteDate: due))
        }
        do {
            try store.save(r, commit: true)
            loadReminders()
            return true
        } catch {
            return false
        }
    }

    /// Clef: "add lunch with Rahul tomorrow at 1pm to my calendar". Returns false without access.
    func addEvent(_ title: String, start: Date, minutes: Double, allDay: Bool) -> Bool {
        guard eventAccess == .granted, let cal = store.defaultCalendarForNewEvents else { return false }
        let e = EKEvent(eventStore: store)
        e.title = title
        e.calendar = cal
        e.isAllDay = allDay
        e.startDate = start
        e.endDate = allDay ? start.addingTimeInterval(86_400 - 1) : start.addingTimeInterval(max(minutes, 5) * 60)
        do {
            try store.save(e, span: .thisEvent, commit: true)
            selectedDay = self.cal.startOfDay(for: start)
            month = start
            reload()
            return true
        } catch {
            return false
        }
    }

    /// Clef: "what do I have on friday": select that day in the grid and say what's on it.
    func show(day: Date) -> String {
        selectedDay = cal.startOfDay(for: day)
        month = day
        guard eventAccess == .granted else { return "I need access to your calendar first" }
        let name = cal.isDateInToday(day) ? "today" : cal.isDateInTomorrow(day) ? "tomorrow"
            : day.formatted(.dateTime.weekday(.wide))
        switch dayEvents.count {
        case 0: return "Nothing on your calendar \(name)"
        case 1: return "One event \(name): \(Self.said(dayEvents[0]))"
        default:
            return "\(dayEvents.count) events \(name). First: \(Self.said(dayEvents[0]))"
        }
    }

    private static func said(_ e: CalEvent) -> String {
        e.allDay ? "\(e.title), all day" : "\(e.title) at \(e.start.formatted(date: .omitted, time: .shortened))"
    }

    /// Clef: "move the dentist to friday at 3". Finds the event by title in the next four weeks
    /// (or "my 3pm" by its start time today), keeps its length. Returns the moved event's title.
    func moveEvent(matching text: String, to start: Date) -> String? {
        guard eventAccess == .granted else { return nil }
        let from = cal.startOfDay(for: .now)
        let found = events(from: from, to: from.addingTimeInterval(28 * 86_400)).filter { $0.calendar.allowsContentModifications }
        let needle = text.lowercased().trimmingCharacters(in: .whitespaces)
        let hit = found.first { ($0.title ?? "").lowercased().contains(needle) }
            ?? found.first { needle.contains(($0.title ?? "\u{0}").lowercased()) }
            ?? Self.byTime(needle, in: found.filter { cal.isDateInToday($0.startDate) })
        guard let e = hit else { return nil }
        let length = e.endDate.timeIntervalSince(e.startDate)
        e.startDate = start
        e.endDate = start.addingTimeInterval(length)
        do {
            try store.save(e, span: .thisEvent, commit: true)
            selectedDay = cal.startOfDay(for: start)
            month = start
            reload()
            return e.title
        } catch {
            return nil
        }
    }

    /// Free stretches of at least `minutes` between 9:00 and 18:00 (from now, if today).
    func freeTime(on day: Date, minutes: Double) -> String {
        guard eventAccess == .granted else { return "I need access to your calendar first" }
        let start = cal.date(bySettingHour: 9, minute: 0, second: 0, of: day) ?? day
        let end = cal.date(bySettingHour: 18, minute: 0, second: 0, of: day) ?? day
        var cursor = cal.isDateInToday(day) ? max(start, Date.now) : start
        var gaps: [(Date, Date)] = []
        for e in events(from: start, to: end).filter({ !$0.isAllDay }).sorted(by: { $0.startDate < $1.startDate }) {
            if e.startDate.timeIntervalSince(cursor) >= minutes * 60 { gaps.append((cursor, e.startDate)) }
            cursor = max(cursor, e.endDate)
        }
        if end.timeIntervalSince(cursor) >= minutes * 60 { gaps.append((cursor, end)) }
        selectedDay = cal.startOfDay(for: day)
        month = day
        let name = cal.isDateInToday(day) ? "today" : cal.isDateInTomorrow(day) ? "tomorrow" : day.formatted(.dateTime.weekday(.wide))
        guard !gaps.isEmpty else { return "No free time \(name) between 9 and 6" }
        let t = { (d: Date) in d.formatted(date: .omitted, time: .shortened) }
        let listed = gaps.prefix(3).map { "\(t($0.0))–\(t($0.1))" }.joined(separator: ", ")
        return "Free \(name): \(listed)"
    }

    /// "3pm", "3:30", "15:00" -> the event starting then.
    private static func byTime(_ text: String, in events: [EKEvent]) -> EKEvent? {
        guard let m = text.firstMatch(of: /(\d{1,2})(?::(\d{2}))?\s*(am|pm)?/) else { return nil }
        var hour = Int(m.1) ?? -1
        let minute = m.2.flatMap { Int($0) } ?? 0
        if m.3 == "pm", hour < 12 { hour += 12 }
        if m.3 == nil, hour < 8 { hour += 12 }                   // "my 3" means the afternoon
        return events.first {
            let c = Calendar.current.dateComponents([.hour, .minute], from: $0.startDate)
            return c.hour == hour && c.minute == minute
        }
    }

    /// Deleting: events matching what was said, on `day` if one was said (else the next four weeks).
    /// A day with no title matches that day's events. Returned as id / title / when.
    func findEvents(matching text: String, on day: Date?) -> [[String: String]] {
        guard eventAccess == .granted else { return [] }
        let (from, to): (Date, Date) = day.map { dayRange($0) }
            ?? (cal.startOfDay(for: .now), cal.startOfDay(for: .now).addingTimeInterval(28 * 86_400))
        let all = events(from: from, to: to).filter { $0.calendar.allowsContentModifications }
        let needle = text.lowercased().trimmingCharacters(in: .whitespaces)
        let hits = needle.isEmpty ? all : all.filter {
            let t = ($0.title ?? "").lowercased()
            return t.contains(needle) || needle.split(separator: " ").contains { $0.count > 2 && t.contains($0) }
        }
        return hits.prefix(5).map { e in
            let when = e.isAllDay ? e.startDate.formatted(.dateTime.weekday(.abbreviated).day().month())
                : e.startDate.formatted(.dateTime.weekday(.abbreviated).day().month().hour().minute())
            return ["id": e.eventIdentifier ?? "", "title": e.title ?? "Untitled", "when": when]
        }
    }

    /// Deletes one event (this occurrence only). Returns its title.
    func deleteEvent(id: String) -> String? {
        guard eventAccess == .granted, let e = store.event(withIdentifier: id) else { return nil }
        let title = e.title ?? "the event"
        do {
            try store.remove(e, span: .thisEvent, commit: true)
            reload()
            return title
        } catch {
            return nil
        }
    }

    func findReminders(matching text: String) -> [[String: String]] {
        let needle = text.lowercased().trimmingCharacters(in: .whitespaces)
        let hits = needle.isEmpty ? reminders : reminders.filter {
            let t = $0.title.lowercased()
            return t.contains(needle) || needle.split(separator: " ").contains { $0.count > 2 && t.contains($0) }
        }
        return hits.prefix(5).map { r in
            ["id": r.id, "title": r.title, "when": r.due?.formatted(.dateTime.weekday(.abbreviated).day().month().hour().minute()) ?? ""]
        }
    }

    func deleteReminder(id: String) -> String? {
        guard let r = store.calendarItem(withIdentifier: id) as? EKReminder else { return nil }
        let title = r.title ?? "the reminder"
        do {
            try store.remove(r, commit: true)
            reminders.removeAll { $0.id == id }
            return title
        } catch {
            return nil
        }
    }

    /// Clef: "check off the reminder to call the bank".
    func completeReminder(matching text: String) -> ReminderItem? {
        let needle = text.lowercased().trimmingCharacters(in: .whitespaces)
        guard !needle.isEmpty,
              let r = reminders.first(where: { $0.title.lowercased().contains(needle) })
                ?? reminders.first(where: { needle.contains($0.title.lowercased()) && !$0.title.isEmpty })
        else { return nil }
        complete(r.id)
        return r
    }

    var remindersSummary: String {
        guard reminderAccess == .granted else { return "I need access to your reminders first" }
        switch reminders.count {
        case 0: return "No reminders left"
        case 1: return "One reminder: \(reminders[0].title)"
        default: return "\(reminders.count) reminders, starting with \(reminders[0].title)"
        }
    }
}
