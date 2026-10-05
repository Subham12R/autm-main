import Foundation

/// One tab of the notch hub. Raw values match the protocol's `WidgetKind`, so Laya can name them.
enum WidgetID: String, CaseIterable, Identifiable, Codable {
    case home, ask, prompter, skills, music, weather, calendar, todos, reminders, notices, shelf, clipboard, mixer, mirror, coding, usage, system, batteries, screentime, timers
    /// Every other widget as a grid of tiles (the Home · Shelf · Music · Grid layout).
    case grid

    var id: String { rawValue }

    /// Reminders share the Tasks tab with to-dos (split view), so they have no tab of their own.
    static let tabs: [WidgetID] = allCases.filter { $0 != .reminders && $0 != .grid }
    /// Home · Shelf · Music · Grid.
    static let droppyTabs: [WidgetID] = [.home, .shelf, .music, .grid]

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
        case .grid: "Everything"
        case .clipboard: "Clipboard"
        case .mixer: "Sound"
        }
    }

    var symbol: String {
        switch self {
        case .home: "house.fill"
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
        case .grid: "square.grid.2x2.fill"
        case .clipboard: "doc.on.clipboard.fill"
        case .mixer: "slider.horizontal.3"
        }
    }
}

import SwiftUI

extension WidgetID {
    /// The tile color in the Grid and the widget palette.
    var tint: Color {
        switch self {
        case .home, .grid: Color(white: 0.4)
        case .ask: Color(red: 0.45, green: 0.42, blue: 1.0)
        case .prompter: Color(red: 0.98, green: 0.45, blue: 0.3)
        case .skills: Color(red: 1.0, green: 0.3, blue: 0.4)
        case .music: Color(red: 1.0, green: 0.28, blue: 0.42)
        case .weather: Color(red: 0.25, green: 0.6, blue: 1.0)
        case .calendar: Color(red: 1.0, green: 0.3, blue: 0.3)
        case .todos, .reminders: Color(red: 1.0, green: 0.62, blue: 0.1)
        case .notices: Color(red: 1.0, green: 0.36, blue: 0.3)
        case .shelf: Color(red: 0.35, green: 0.55, blue: 1.0)
        case .mirror: Color(red: 0.4, green: 0.75, blue: 0.95)
        case .coding: Color(red: 0.85, green: 0.5, blue: 0.35)
        case .usage: Color(red: 0.6, green: 0.45, blue: 1.0)
        case .system: Color(red: 0.4, green: 0.8, blue: 0.5)
        case .batteries: Color(red: 0.3, green: 0.8, blue: 0.4)
        case .screentime: Color(red: 0.55, green: 0.4, blue: 0.95)
        case .timers: Color(red: 1.0, green: 0.6, blue: 0.15)
        case .clipboard: Color(red: 0.3, green: 0.62, blue: 1.0)
        case .mixer: Color(red: 0.95, green: 0.35, blue: 0.55)
        }
    }
}
