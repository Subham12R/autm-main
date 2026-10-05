import SwiftUI

/// Timers: plain countdowns, or a Pomodoro (focus, break, rounds). A switch picks which.
struct TimersWidget: View {
    let store: TimerStore
    @State private var mode: Mode = .timer

    enum Mode: String, CaseIterable { case timer = "Timer", pomodoro = "Pomodoro" }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                GlassSegments(options: Mode.allCases, title: \.rawValue, selection: $mode)
                Spacer()
                if mode == .timer {
                    ForEach(TimerStore.presets, id: \.self) { s in
                        Button("\(Int(s / 60)) min") { store.start(seconds: s) }
                            .buttonStyle(.rich(.zinc, size: .small))
                    }
                    if !plain.isEmpty {
                        Button("Clear") { for t in plain { store.cancel(t.id) } }
                            .buttonStyle(.rich(.rose, size: .small))
                    }
                }
            }
            if mode == .timer { timers } else { PomodoroPanel(store: store) }
        }
        .onAppear { if store.session != nil && plain.isEmpty { mode = .pomodoro } }
    }

    private var plain: [NotchTimer] { store.timers.filter { !$0.isPomodoro } }

    @ViewBuilder private var timers: some View {
        if plain.isEmpty {
            HubEmpty(symbol: "timer", text: "Pick a preset, or tell Autm “set a timer for 12 minutes”")
        } else {
            HStack(spacing: 10) {
                ForEach(plain.prefix(3)) { t in TimerCard(timer: t, store: store) }
                if plain.count > 3 {
                    Text("+\(plain.count - 3)").font(.system(size: 13, weight: .semibold)).foregroundStyle(Glass.muted)
                }
            }
        }
    }
}

/// The Pomodoro: pick focus, break and rounds; then one big ring for the phase you're in.
private struct PomodoroPanel: View {
    let store: TimerStore
    @AppStorage("pomodoro.focus") private var focus = 25
    @AppStorage("pomodoro.rest") private var rest = 5
    @AppStorage("pomodoro.rounds") private var rounds = 4

    var body: some View {
        if let s = store.session, let t = store.pomodoroTimer {
            TimelineView(.periodic(from: .now, by: 0.5)) { ctx in
                HStack(spacing: 18) {
                    ZStack {
                        Circle().stroke(.white.opacity(0.1), lineWidth: 7)
                        Circle()
                            .trim(from: 0, to: 1 - t.progress(at: ctx.date))
                            .stroke(t.isPaused ? Glass.amber : s.resting ? Color(red: 0.36, green: 0.62, blue: 0.98) : Glass.accent,
                                    style: StrokeStyle(lineWidth: 7, lineCap: .round))
                            .rotationEffect(.degrees(-90))
                        Text(TimerStore.format(t.remaining(at: ctx.date)))
                            .font(.system(size: 20, weight: .semibold).monospacedDigit())
                            .foregroundStyle(Glass.text)
                    }
                    .frame(width: 104, height: 104)
                    VStack(alignment: .leading, spacing: 6) {
                        Text(s.resting ? "Break" : "Focus")
                            .font(.system(size: 22, weight: .bold)).tracking(-0.5).foregroundStyle(Glass.text)
                        Text("Round \(s.round) of \(s.rounds)").font(.system(size: 12.5, weight: .medium)).foregroundStyle(Glass.muted)
                        HStack(spacing: 6) {
                            Button(t.isPaused ? "Resume" : "Pause") { store.togglePause(t.id) }
                                .buttonStyle(.rich(.zinc, size: .small))
                            Button("Skip") { store.skipPhase() }.buttonStyle(.rich(.zinc, size: .small))
                            Button("Stop") { store.stopPomodoro() }.buttonStyle(.rich(.rose, size: .small))
                        }
                    }
                    Spacer(minLength: 0)
                }
            }
        } else {
            HStack(alignment: .center, spacing: 16) {
                VStack(alignment: .leading, spacing: 8) {
                    Choice(title: "Focus", values: [15, 25, 45, 50], unit: "min", value: $focus)
                    Choice(title: "Break", values: [5, 10, 15], unit: "min", value: $rest)
                    Choice(title: "Rounds", values: [2, 4, 6], unit: "", value: $rounds)
                }
                Spacer(minLength: 0)
                Button("Start") {
                    store.pomodoro(focus: TimeInterval(focus * 60), rest: TimeInterval(rest * 60), rounds: rounds)
                }
                .buttonStyle(.rich(.emerald, size: .large))
            }
        }
    }

    private struct Choice: View {
        let title: String
        let values: [Int]
        let unit: String
        @Binding var value: Int

        var body: some View {
            HStack(spacing: 6) {
                Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(Glass.muted).frame(width: 52, alignment: .leading)
                ForEach(values, id: \.self) { v in
                    Button { value = v } label: {
                        Text(unit.isEmpty ? "\(v)" : "\(v) \(unit)")
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(value == v ? Glass.text : Glass.muted)
                            .padding(.horizontal, 9).frame(height: 24)
                            .background(Capsule().fill(.white.opacity(value == v ? 0.16 : 0.05)))
                    }
                    .buttonStyle(.plain)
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
