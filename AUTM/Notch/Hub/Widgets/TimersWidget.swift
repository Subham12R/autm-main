import SwiftUI

/// Timers: plain countdowns, or a Pomodoro (focus, break, rounds). A switch picks which.
struct TimersWidget: View {
    let store: TimerStore
    @State private var mode: Mode = .focus

    enum Mode: String, CaseIterable { case focus = "Focus", timer = "Timers", pomodoro = "Pomodoro" }

    var body: some View {
        if mode == .focus {
            FocusDial(store: store, mode: $mode)
        } else {
            list
        }
    }

    private var list: some View {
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

/// Focus, Droppy style: Focus / Break, a ruler you drag to the minutes you want, Start, the chime and
/// the stopwatch, and the time in big amber digits. While it runs: pause, stop, and the countdown.
private struct FocusDial: View {
    let store: TimerStore
    @Binding var mode: TimersWidget.Mode
    @AppStorage("focus.minutes") private var focusMinutes = 25
    @AppStorage("focus.breakMinutes") private var breakMinutes = 5
    @AppStorage("AUTMTimerSound") private var sound = true
    @State private var resting = false
    @State private var dragStart: Int?

    private var minutes: Int { resting ? breakMinutes : focusMinutes }
    private static let spacing: CGFloat = 12          // points per minute on the ruler
    /// Any timer, not only the ones this dial started: "set a 5 minute timer" shows here too.
    private var running: NotchTimer? { store.featured }

    var body: some View {
        if let t = running {
            TimelineView(.periodic(from: .now, by: 1)) { ctx in
                HStack(spacing: 14) {
                    CircleButton(symbol: t.isPaused ? "play.fill" : "pause.fill", tint: Glass.amber, size: 52) { store.togglePause(t.id) }
                    CircleButton(symbol: "xmark", size: 52) { store.cancel(t.id) }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(t.name)
                            .font(.system(size: 20, weight: .bold))
                            .foregroundStyle(Glass.amber.opacity(0.9))
                            .lineLimit(1)
                        if store.timers.count > 1 {
                            Button("+\(store.timers.count - 1) more") { mode = .timer }
                                .buttonStyle(.plain)
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(Glass.faint)
                        }
                    }
                    Text(TimerStore.format(t.remaining(at: ctx.date)))
                        .font(.system(size: 64, weight: .bold).monospacedDigit())
                        .tracking(-2)
                        .foregroundStyle(Glass.amber)
                        .contentTransition(.numericText(countsDown: true))
                        .animation(.smooth, value: Int(t.remaining(at: ctx.date)))
                }
                .frame(maxHeight: .infinity)
            }
        } else {
            VStack(spacing: 8) {
                HStack(spacing: 8) {
                    Spacer()
                    pill("Focus", on: !resting) { resting = false }
                    pill("Break", on: resting) { resting = true }
                    Spacer()
                }
                .overlay(alignment: .trailing) {
                    Button("Timers") { mode = .timer }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Glass.faint)
                }
                ruler
                HStack(spacing: 12) {
                    Button { store.start(seconds: Double(minutes * 60), label: resting ? "Break" : "Focus") } label: {
                        Text("Start Timer")
                            .font(.system(size: 17, weight: .bold))
                            .foregroundStyle(Glass.amber)
                            .padding(.horizontal, 26).frame(height: 44)
                            .background(Capsule().fill(Glass.amber.opacity(0.2)))
                    }
                    .buttonStyle(PressableStyle())
                    CircleButton(symbol: sound ? "speaker.wave.2.fill" : "speaker.slash.fill", tint: Glass.amber, size: 44) { sound.toggle() }
                        .help(sound ? "Chime when it ends" : "No chime")
                    CircleButton(symbol: store.stopwatchRunning ? "stopwatch.fill" : "stopwatch", size: 44) {
                        store.stopwatchRunning ? _ = store.stopStopwatch() : store.startStopwatch()
                    }
                    .help("Stopwatch")
                    Spacer()
                    Text(String(format: "%d:00", minutes))
                        .font(.system(size: 48, weight: .bold).monospacedDigit())
                        .tracking(-1.5)
                        .foregroundStyle(Glass.amber)
                        .contentTransition(.numericText())
                        .animation(.snappy, value: minutes)
                }
            }
        }
    }

    private func pill(_ title: String, on: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(on ? Glass.amber : .white.opacity(0.6))
                .padding(.horizontal, 16).frame(height: 30)
                .background(Capsule().fill(on ? Glass.amber.opacity(0.22) : .white.opacity(0.08)))
        }
        .buttonStyle(PressableStyle())
    }

    /// Ticks a minute apart, labels every five; drag sideways to pick, the ▲ marks the choice.
    private var ruler: some View {
        GeometryReader { g in
            let mid = g.size.width / 2
            ZStack(alignment: .topLeading) {
                ForEach(1...120, id: \.self) { m in
                    let x = mid + CGFloat(m - minutes) * Self.spacing
                    if x > -10 && x < g.size.width + 10 {
                        let dist = abs(x - mid) / mid
                        let fade = max(0, 1 - dist * dist)
                        VStack(spacing: 4) {
                            Text(m % 5 == 0 ? "\(m)" : " ")
                                .font(.system(size: 13, weight: .bold).monospacedDigit())
                                .foregroundStyle(m == minutes ? .white : Glass.amber.opacity(0.8))
                                .fixedSize()
                            Capsule()
                                .fill(m == minutes ? .white : Glass.amber)
                                .frame(width: 2.5, height: m % 5 == 0 ? 26 : 20)
                        }
                        .opacity(m == minutes ? 1 : 0.25 + 0.75 * fade)
                        .position(x: x, y: 24)
                        .onTapGesture { set(m) }
                    }
                }
                Image(systemName: "triangle.fill")
                    .font(.system(size: 9))
                    .foregroundStyle(Glass.amber)
                    .position(x: mid, y: 52)
            }
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 2)
                .onChanged { v in
                    let start = dragStart ?? minutes
                    dragStart = start
                    set(start - Int((v.translation.width / Self.spacing).rounded()))
                }
                .onEnded { _ in dragStart = nil })
        }
        .frame(height: 58)
        .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.12),
                                     .init(color: .black, location: 0.88), .init(color: .clear, location: 1)],
                             startPoint: .leading, endPoint: .trailing))
    }

    private func set(_ m: Int) {
        let v = min(120, max(1, m))
        guard v != minutes else { return }
        if resting { breakMinutes = v } else { focusMinutes = v }
        NSHapticFeedbackManager.defaultPerformer.perform(.alignment, performanceTime: .now)
    }
}
