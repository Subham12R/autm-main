import Foundation

/// One tab of the notch hub. Raw values match the protocol's `WidgetKind`, so Laya can name them.
enum WidgetID: String, CaseIterable, Identifiable, Codable {
    case home, ask, prompter, skills, music, weather, calendar, todos, reminders, notices, shelf, mirror, coding, usage, system, batteries, screentime, timers

    var id: String { rawValue }

    /// Reminders share the Tasks tab with to-dos (split view), so they have no tab of their own.
    static let tabs: [WidgetID] = allCases.filter { $0 != .reminders }

    /// The tab that shows this widget.
    var tab: WidgetID { self == .reminders ? .todos : self }

    var title: String {
        switch self {
        case .home: "Autm"
        case .ask: "Ask Autm"
        case .prompter: "Teleprompter"
        case .skills: "Skills"
        case .music: "Now Playing"
        case .weather: "Weather"
        case .calendar: "Calendar"
        case .todos, .reminders: "Tasks"
        case .system: "System"
        case .screentime: "Screen Time"
        case .usage: "AI Usage"
        case .coding: "AI Coding"
        case .batteries: "Batteries"
        case .timers: "Timers"
        case .shelf: "Shelf"
        case .notices: "Alerts"
        case .mirror: "Mirror"
        }
    }

    var symbol: String {
        switch self {
        case .home: "square.grid.2x2.fill"
        case .ask: "sparkles"
        case .prompter: "text.line.first.and.arrowtriangle.forward"
        case .skills: "record.circle"
        case .music: "music.note"
        case .weather: "cloud.sun.fill"
        case .calendar: "calendar"
        case .todos, .reminders: "checklist"
        case .system: "gauge.with.dots.needle.33percent"
        case .screentime: "hourglass"
        case .usage: "chart.bar.fill"
        case .coding: "apple.terminal"
        case .batteries: "battery.100percent"
        case .timers: "timer"
        case .shelf: "tray.full.fill"
        case .notices: "bell.badge.fill"
        case .mirror: "person.crop.square.fill"
        }
    }
}
