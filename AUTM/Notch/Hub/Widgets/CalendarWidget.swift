import SwiftUI

/// Calendar: month grid (dots on busy days) beside the selected day's events.
struct CalendarWidget: View {
    let store: CalendarStore

    var body: some View {
        if store.eventAccess != .granted {
            HubEmpty(symbol: "calendar.badge.exclamationmark",
                     text: store.eventAccess == .denied
                        ? "Calendar access is off. Turn it on in System Settings › Privacy"
                        : "See your day without opening Calendar",
                     button: store.eventAccess == .denied ? nil : "Allow Calendar") {
                Task { await store.requestEvents() }
            }
        } else {
            HStack(alignment: .top, spacing: 0) {
                MonthGrid(store: store)
                    .frame(width: 280)
                Rectangle().fill(Glass.hairline).frame(width: 1).padding(.horizontal, 14)
                VStack(alignment: .leading, spacing: 8) {
                    HubLabel(text: Calendar.current.isDateInToday(store.selectedDay)
                             ? "Today" : store.selectedDay.formatted(.dateTime.weekday(.wide).day().month()))
                    if store.dayEvents.isEmpty {
                        Text("No events")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(Glass.faint)
                    }
                    ScrollView(.vertical, showsIndicators: false) {
                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(store.dayEvents) { e in
                                EventRow(event: e)
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 5)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .glassCard(radius: 9)
                            }
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

private struct MonthGrid: View {
    let store: CalendarStore
    private let cal = Calendar.current

    var body: some View {
        let days = cells()
        VStack(spacing: 2) {
            HStack {
                HubIconButton(symbol: "chevron.left", size: 10) { shift(-1) }
                Spacer()
                Text(store.month.formatted(.dateTime.month(.wide).year()))
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(Glass.text)
                Spacer()
                HubIconButton(symbol: "chevron.right", size: 10) { shift(1) }
            }
            HStack(spacing: 0) {
                ForEach(Array(cal.veryShortStandaloneWeekdaySymbols.rotated(by: cal.firstWeekday - 1).enumerated()),
                        id: \.offset) { _, s in
                    Text(s)
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundStyle(Glass.faint)
                        .frame(maxWidth: .infinity)
                }
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 0), count: 7), spacing: 0) {
                ForEach(days, id: \.self) { day in
                    DayCell(day: day, store: store, inMonth: cal.isDate(day, equalTo: store.month, toGranularity: .month))
                }
            }
        }
    }

    private func shift(_ months: Int) {
        store.month = cal.date(byAdding: .month, value: months, to: store.month) ?? store.month
    }

    /// Whole weeks covering the month.
    private func cells() -> [Date] {
        guard let interval = cal.dateInterval(of: .month, for: store.month),
              let first = cal.dateInterval(of: .weekOfMonth, for: interval.start)?.start else { return [] }
        let count = Int(ceil(interval.end.timeIntervalSince(first) / 86400 / 7)) * 7
        return (0..<count).compactMap { cal.date(byAdding: .day, value: $0, to: first) }
    }
}

private struct DayCell: View {
    let day: Date
    let store: CalendarStore
    let inMonth: Bool

    var body: some View {
        let cal = Calendar.current
        let n = cal.component(.day, from: day)
        let today = cal.isDateInToday(day)
        let selected = cal.isDate(day, inSameDayAs: store.selectedDay)
        Button { store.selectedDay = cal.startOfDay(for: day) } label: {
            VStack(spacing: 1) {
                Text("\(n)")
                    .font(.system(size: 11, weight: today ? .bold : .medium).monospacedDigit())
                    .foregroundStyle(today ? .white : inMonth ? Glass.text : Glass.faint.opacity(0.6))
                    .frame(width: 20, height: 18)
                    .background {
                        if today { Circle().fill(Glass.accent) }
                        else if selected { Circle().fill(.white.opacity(0.14)) }
                    }
                Circle()
                    .fill(inMonth && store.eventDays.contains(n) ? Glass.accent.opacity(0.9) : .clear)
                    .frame(width: 3, height: 3)
            }
            .frame(maxWidth: .infinity, minHeight: 22)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

private extension Array {
    func rotated(by n: Int) -> [Element] {
        guard !isEmpty else { return self }
        let k = ((n % count) + count) % count
        return Array(self[k...] + self[..<k])
    }
}
