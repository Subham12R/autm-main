import SwiftUI

/// Timers: quick presets, then each running timer with a ring.
struct TimersWidget: View {
    let store: TimerStore

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                ForEach(TimerStore.presets, id: \.self) { s in
                    Button("\(Int(s / 60)) min") { store.start(seconds: s) }
                        .buttonStyle(.rich(.zinc, size: .small))
                }
                Spacer()
                if !store.timers.isEmpty {
                    Button("Clear") { store.cancelAll() }
                        .buttonStyle(.rich(.rose, size: .small))
                }
            }
            if store.timers.isEmpty {
                HubEmpty(symbol: "timer", text: "Pick a preset, or tell Autm “set a timer for 12 minutes”")
            } else {
                HStack(spacing: 10) {
                    ForEach(store.timers.prefix(3)) { t in TimerCard(timer: t, store: store) }
                    if store.timers.count > 3 {
                        Text("+\(store.timers.count - 3)")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(Glass.muted)
                    }
                }
            }
        }
    }
}

private struct TimerCard: View {
    let timer: NotchTimer
    let store: TimerStore

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { ctx in
            HStack(spacing: 12) {
                ZStack {
                    Circle().stroke(.white.opacity(0.1), lineWidth: 4)
                    Circle()
                        .trim(from: 0, to: 1 - timer.progress(at: ctx.date))
                        .stroke(timer.isPaused ? Glass.amber : Glass.accent,
                                style: StrokeStyle(lineWidth: 4, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                }
                .frame(width: 44, height: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text(TimerStore.format(timer.remaining(at: ctx.date)))
                        .font(.system(size: 22, weight: .medium).monospacedDigit())
                        .foregroundStyle(Glass.text)
                    Text(timer.label)
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(Glass.muted)
                        .lineLimit(1)
                }
                VStack(spacing: 4) {
                    HubIconButton(symbol: timer.isPaused ? "play.fill" : "pause.fill", size: 10.5, filled: true) {
                        store.togglePause(timer.id)
                    }
                    HubIconButton(symbol: "xmark", size: 9.5) { store.cancel(timer.id) }
                }
            }
            .padding(12)
            .glassCard(radius: 14)
        }
    }
}
