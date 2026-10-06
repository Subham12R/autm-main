import SwiftUI

/// Home: Autm itself on the left (the mascot, a hello, what it's up to); the date and what's
/// playing on the right. No dividers, nothing else.
struct HomeWidget: View {
    let state: NotchState
    let hub: HubModel

    var body: some View {
        HStack(alignment: .center, spacing: 24) {
            VStack(alignment: .leading, spacing: 8) {
                BlobView(size: 62, state: state.blob, paused: false)
                    .frame(width: 66, height: 66, alignment: .leading)
                Text("Hi, \(Self.firstName)")
                    .font(.system(size: 24, weight: .bold))
                    .tracking(-0.6)
                    .foregroundStyle(.white)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                TimelineView(.periodic(from: .now, by: 6)) { ctx in
                    let line = state.headline(at: ctx.date)
                    Text(line)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(Glass.muted)
                        .lineLimit(2)
                        .id(line)
                        .transition(.opacity)
                        .animation(Theme.textSwap, value: line)
                }
            }
            .padding(.leading, 18)                     // clear of the rounded edge
            .frame(width: 220, alignment: .leading)
            Spacer(minLength: 0)
            VStack(alignment: .leading, spacing: 16) {
                DayStrip(state: state, hub: hub)
                MusicRow(state: state, hub: hub)
            }
            .frame(width: 320, alignment: .leading)
        }
        .frame(maxHeight: .infinity)
    }

    /// "Subham" from the Mac account's full name.
    static let firstName: String = {
        let full = NSFullUserName().trimmingCharacters(in: .whitespaces)
        return full.split(separator: " ").first.map(String.init) ?? (full.isEmpty ? "there" : full)
    }()
}

/// Artwork with the player's round badge, the track, small controls; or a nudge to start some music.
struct MusicRow: View {
    let state: NotchState
    let hub: HubModel

    /// Side by side when there's room; art over the title in a narrow card.
    var body: some View {
        ViewThatFits(in: .horizontal) {
            wide
            compact
        }
    }

    @ViewBuilder private var compact: some View {
        let music = hub.music
        VStack(alignment: .leading, spacing: 6) {
            if let t = music.track {
                BadgedArtwork(store: music, size: 52)
                Text(t.title.isEmpty ? "Unknown" : t.title)
                    .font(.system(size: 13.5, weight: .bold)).foregroundStyle(.white).lineLimit(1)
                Text(t.artist).font(.system(size: 11.5, weight: .medium)).foregroundStyle(.white.opacity(0.5)).lineLimit(1)
                HStack(spacing: 14) {
                    HubIconButton(symbol: "backward.end.fill", size: 12, tint: .white) { music.previous() }
                    HubIconButton(symbol: music.playing ? "pause.fill" : "play.fill", size: 15,
                                  tint: hub.settings.artworkTint ? music.accent : .white) { music.playPause() }
                    HubIconButton(symbol: "forward.end.fill", size: 12, tint: .white) { music.next() }
                }
                .offset(x: -6)
            } else {
                Image(systemName: "music.note")
                    .font(.system(size: 18, weight: .medium)).foregroundStyle(Glass.faint)
                    .frame(width: 52, height: 52)
                    .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(.white.opacity(0.06)))
                Spacer(minLength: 0)
                Text("Nothing playing").font(.system(size: 13.5, weight: .bold)).foregroundStyle(.white).lineLimit(1)
                Button("Open a player") { state.tab = .music }
                    .buttonStyle(.plain).font(.system(size: 11.5, weight: .medium)).foregroundStyle(Glass.muted)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    @ViewBuilder private var wide: some View {
        let music = hub.music
        if let t = music.track {
            let tint = hub.settings.artworkTint ? music.accent : .white
            HStack(alignment: .center, spacing: 14) {
                BadgedArtwork(store: music, size: 78)
                VStack(alignment: .leading, spacing: 3) {
                    Text(t.title.isEmpty ? "Unknown" : t.title)
                        .font(.system(size: 16, weight: .bold))
                        .tracking(-0.2)
                        .foregroundStyle(.white)
                        .lineLimit(1)
                    Text(t.artist)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(.white.opacity(0.5))
                        .lineLimit(1)
                    HStack(spacing: 18) {
                        HubIconButton(symbol: "backward.end.fill", size: 13, tint: .white) { music.previous() }
                        HubIconButton(symbol: music.playing ? "pause.fill" : "play.fill", size: 17, tint: tint) { music.playPause() }
                        HubIconButton(symbol: "forward.end.fill", size: 13, tint: .white) { music.next() }
                    }
                    .padding(.top, 2)
                    .offset(x: -6)
                }
            }
            .onTapGesture(count: 2) { state.tab = .music }
        } else {
            HStack(spacing: 12) {
                Image(systemName: "music.note")
                    .font(.system(size: 18, weight: .medium))
                    .foregroundStyle(Glass.faint)
                    .frame(width: 78, height: 78)
                    .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(.white.opacity(0.06)))
                VStack(alignment: .leading, spacing: 3) {
                    Text("Nothing playing").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                    Button("Open a player") { state.tab = .music }
                        .buttonStyle(.plain)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Glass.muted)
                }
            }
        }
    }
}

/// "Oct" and the days around today (today in the accent, with its weekday), then today's events.
struct DayStrip: View {
    let state: NotchState
    let hub: HubModel
    private let cal = Calendar.current
    private static let blue = Glass.accent          // today, in Autm's accent

    var body: some View {
        let today = cal.startOfDay(for: .now)
        VStack(alignment: .leading, spacing: 8) {
            // just today: "MONDAY" over "Oct 5", the day in Autm's accent; tap for the calendar
            Button {
                hub.calendar.selectedDay = today
                state.tab = .calendar
                hub.activate(.calendar)
            } label: {
                VStack(alignment: .leading, spacing: 0) {
                    Text(today.formatted(.dateTime.weekday(.wide)).uppercased())
                        .font(.system(size: 11, weight: .bold))
                        .tracking(0.8)
                        .foregroundStyle(Self.blue)
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(today.formatted(.dateTime.month(.abbreviated)))
                            .foregroundStyle(.white)
                        Text("\(cal.component(.day, from: today))")
                            .foregroundStyle(Self.blue)
                    }
                    .font(.system(size: 38, weight: .bold).monospacedDigit())
                    .tracking(-1)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("Open the calendar")
            agenda
        }
    }

    @ViewBuilder private var agenda: some View {
        let events = hub.calendar.todayEvents.filter { $0.allDay || $0.end > .now }.prefix(2)
        let reminders = hub.calendar.reminders.prefix(events.isEmpty ? 2 : 1)
        if hub.calendar.eventAccess != .granted {
            Button { Task { await hub.calendar.requestEvents() } } label: {
                Label("Show your calendar here", systemImage: "calendar.badge.plus")
                    .frame(maxWidth: .infinity)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.55))
            }
            .buttonStyle(.plain)
        } else if !events.isEmpty || !reminders.isEmpty {
            VStack(alignment: .leading, spacing: 7) {
                ForEach(Array(events)) { e in
                    HStack(spacing: 8) {
                        Capsule().fill(e.color).frame(width: 3, height: 16)
                        Text(e.title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                        Spacer(minLength: 4)
                        Text(e.allDay ? "All day" : e.start.formatted(date: .omitted, time: .shortened))
                            .font(.system(size: 11, weight: .medium).monospacedDigit())
                            .foregroundStyle(.white.opacity(0.45))
                    }
                }
                ForEach(Array(reminders)) { r in
                    HStack(spacing: 8) {
                        CheckCircle(done: false, color: Self.blue) { hub.calendar.complete(r.id) }
                        Text(r.title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                        Spacer(minLength: 4)
                        if let due = r.due {
                            Text(due.formatted(date: .omitted, time: .shortened))
                                .font(.system(size: 11, weight: .medium).monospacedDigit())
                                .foregroundStyle(.white.opacity(0.45))
                        }
                    }
                }
            }
        }
    }
}

/// Colored bar, title, time.
struct EventRow: View {
    let event: CalEvent

    var body: some View {
        HStack(spacing: 8) {
            Capsule().fill(event.color).frame(width: 3.5, height: 28)
            VStack(alignment: .leading, spacing: 1) {
                Text(event.title)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(Glass.text)
                    .lineLimit(1)
                Text(event.allDay ? "All day"
                     : "\(event.start.formatted(date: .omitted, time: .shortened)) – \(event.end.formatted(date: .omitted, time: .shortened))")
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(Glass.muted)
            }
        }
    }
}
