import SwiftUI

/// Left wing of the closed notch when no task is running: charging (briefly), a running timer,
/// a meeting about to start, or the album art of what's playing.
struct LiveActivity: View {
    let hub: HubModel

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            Group {
                if let b = hub.chargingFlash {
                    HStack(spacing: 2) {
                        Image(systemName: "bolt.fill").foregroundStyle(Glass.accent)
                        Text("\(b.percent)%").foregroundStyle(Theme.textPrimary)
                    }
                    .font(.system(size: 11, weight: .semibold).monospacedDigit())
                } else if let t = hub.timers.soonest {
                    Text(TimerStore.short(t.remaining(at: ctx.date)))
                        .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                        .foregroundStyle(Glass.amber)
                } else if let e = hub.calendar.upcoming(within: Double(hub.settings.meetingLead), at: ctx.date) {
                    HStack(spacing: 3) {
                        Circle().fill(e.color).frame(width: 5, height: 5)
                        Text("\(max(1, Int(e.start.timeIntervalSince(ctx.date) / 60)))m")
                            .foregroundStyle(Theme.textPrimary)
                    }
                    .font(.system(size: 11, weight: .semibold).monospacedDigit())
                    .help(e.title)
                } else if hub.music.track != nil, hub.music.playing {
                    Group {
                        if let art = hub.music.artwork {
                            Image(nsImage: art).resizable().scaledToFill()
                        } else {
                            Image(systemName: "music.note")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(Theme.textMuted)
                        }
                    }
                    .frame(width: 18, height: 18)
                    .clipShape(RoundedRectangle(cornerRadius: 4.5, style: .continuous))
                }
            }
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(maxWidth: Theme.wing - 14)
        }
    }
}

/// Four bars bouncing at different speeds (music is playing).
struct Equalizer: View {
    var paused = false
    var tint: Color = Glass.accent

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 20, paused: paused)) { ctx in
            let t = ctx.date.timeIntervalSinceReferenceDate
            HStack(alignment: .center, spacing: 2) {
                ForEach(0..<4, id: \.self) { i in
                    let speed = [5.1, 7.3, 4.2, 6.4][i]
                    let h = 0.35 + 0.65 * abs(sin(t * speed + Double(i)))
                    Capsule()
                        .fill(tint)
                        .frame(width: 2.5, height: 13 * h)
                }
            }
            .frame(height: 13)
        }
    }
}
