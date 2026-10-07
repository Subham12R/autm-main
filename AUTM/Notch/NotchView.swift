import SwiftUI

struct NotchView: View {
    /// The newest words of a live transcript, cut at a word ("…the booking to my calendar"), never mid-word
    /// ("…d the booking"), which is what head truncation over two lines did.
    static func newestWords(_ s: String, max: Int) -> String {
        guard s.count > max else { return s }
        let tail = s.suffix(max)
        guard let space = tail.firstIndex(of: " ") else { return "…" + tail }
        return "…" + tail[tail.index(after: space)...]
    }

    let state: NotchState
    let hub: HubModel

    var body: some View {
        let e = state.expanded
        let shown = state.revealed
        let size = e ? state.expandedSize : (shown ? state.restingSize : state.hiddenSize)
        let activity = ActivityCenter.shared
        let r = e ? (state.showsHub ? Theme.hubRadii : Theme.expandedRadii)
            : state.showsBanner ? Theme.expandedRadii : Theme.collapsedRadii
        let shape = NotchShape(topRadius: r.top, bottomRadius: r.bottom, floating: state.floating)

        ZStack(alignment: .top) {
            NotchSurface(shape: shape, open: e)
            Group {
                if let level = state.level {
                    LevelBar(level: level, state: state).transition(.opacity.combined(with: .offset(y: -6)))
                } else if state.showsBanner, let banner = activity.banner {
                    // its own width: the stack is as wide as the (hidden) open notch, and a banner that filled
                    // that got centred in the smaller shape with both ends cut off
                    ActivityBannerView(banner: banner, center: activity,
                                       inset: state.floating ? 22 : Theme.expandedRadii.top + 16)
                        .frame(width: size.width, height: NotchState.bannerRow)
                        .padding(.top, state.bannerTop)
                        .id(banner.id)
                        .transition(.opacity.combined(with: .scale(scale: 0.9, anchor: .top)))
                } else {
                    collapsedContent.transition(.opacity)
                }
            }
                .opacity(e || !shown ? 0 : 1)
                .animation(e ? Theme.contentOut : Theme.contentIn, value: e)
            Group {
                if let request = state.pendingConfirm {
                    ConfirmView(request: request, listening: state.replyListening, level: state.micLevel) {
                        request.resolve($0)
                    }
                    .padding(.horizontal, 24)
                    .padding(.top, state.collapsedSize.height + 6)
                    .frame(width: Theme.confirmSize.width, height: Theme.confirmSize.height, alignment: .top)
                } else if let request = state.pendingAsk {
                    AskView(request: request, listening: state.replyListening, level: state.micLevel)
                        .padding(.horizontal, 24)
                        .padding(.top, state.collapsedSize.height + 6)
                        .frame(width: Theme.confirmSize.width, height: Theme.confirmSize.height, alignment: .top)
                } else if state.showsHub {
                    HubView(state: state, hub: hub)
                        .transition(.opacity)
                } else {
                    expandedContent
                        .transition(.opacity)
                }
            }
            .opacity(e ? 1 : 0)
            .scaleEffect(e ? 1 : 0.94, anchor: .top)
            .blur(radius: e ? 0 : 5)
            .animation(e ? Theme.contentIn : Theme.contentOut, value: e)
            .animation(Theme.textSwap, value: state.showsHub)
        }
        .frame(width: size.width, height: size.height, alignment: .top)
        .clipShape(shape)
        // the tab capsule floats under the open hub, outside the notch's own shape
        .overlay(alignment: .bottom) {
            if state.showsCapsule {
                FloatingTabBar(state: state, hub: hub)
                    .offset(y: Theme.capsuleGap + Theme.capsuleHeight)
                    .transition(.asymmetric(insertion: .opacity.combined(with: .offset(y: -14)).combined(with: .scale(scale: 0.92, anchor: .top))
                                                .animation(Theme.open.delay(0.06)),
                                            removal: .opacity.animation(.easeIn(duration: 0.12))))
            }
        }
        // reveal: grow out of the hardware notch, or slide down from the top edge without one
        .offset(y: shown || (state.hasHardwareNotch && !state.floating) ? state.topInset : -size.height - 2)
        .animation(Theme.reveal, value: shown)
        .animation(e ? Theme.open : Theme.close, value: e)
        .animation(.spring(duration: 0.28, bounce: 0.2), value: state.level == nil)
        .animation(Theme.open, value: state.showsBanner)
        .animation(Theme.open, value: state.hubHeight)
        // satellites: small round activities beside the closed notch
        .overlay(alignment: .top) {
            if !e && shown && !state.showsBanner && state.level == nil && Appearance.shared.satellites {
                satellites(width: size.width, height: size.height)
            }
        }
        // fixed window size; only the content above animates
        .frame(width: Theme.panelSize.width, height: Theme.panelSize.height, alignment: .top)
    }

    // Collapsed: target app icon in the left wing (while a task exists),
    // blob in the right wing; its own state shows working / done / failed.
    private var collapsedContent: some View {
        let notchWidth = state.collapsedSize.width - 2 * Theme.wing
        return HStack(spacing: 0) {
            // the mascot on the left; what's happening on the right
            leadingWing
                .frame(width: Theme.wing)
            Spacer().frame(width: notchWidth)
            ZStack {
                if state.learning {
                    LearningDot(size: 8)
                        .transition(.opacity)
                } else if state.isVoiceActive {
                    LevelMeter(level: state.micLevel, height: 12, barWidth: 2)
                        .transition(.opacity)
                } else if let task = state.task {
                    WorkGlyph(task: task)
                        .transition(.opacity.combined(with: .scale(scale: 0.8)))
                } else if let job = hub.shelfActions.job {
                    HStack(spacing: 4) {                                // zip / convert running: its progress
                        JobRing(progress: job.progress).frame(width: 13, height: 13)
                        if let p = job.progress {
                            Text("\(Int(p * 100))%").font(.system(size: 10.5, weight: .semibold).monospacedDigit())
                                .foregroundStyle(Color(red: 0.4, green: 0.65, blue: 1.0))
                        }
                    }
                    .fixedSize()
                    .transition(.opacity.combined(with: .scale(scale: 0.85)))
                } else if ScreenRecorder.shared.isActive {
                    RecordingWing(recorder: ScreenRecorder.shared)         // a red dot and the time
                        .transition(.opacity.combined(with: .scale(scale: 0.85)))
                } else if hub.settings.liveActivities, ActivityCenter.shared.call != nil {
                    CallWaveform()                                     // a call: its sound, in green
                        .transition(.opacity)
                } else if hub.settings.liveActivities, NoticeWing.showing(hub.notices) {
                    NoticeWing(center: hub.notices)                    // a delivery / ride, or who just notified
                        .transition(.opacity.combined(with: .scale(scale: 0.85)))
                } else if hub.settings.liveActivities, hub.music.playing {
                    Equalizer(paused: state.expanded)                 // music playing, nothing else going on
                        .transition(.opacity)
                } else if hub.settings.liveActivities {
                    LiveActivity(hub: hub)
                        .transition(.opacity)
                }
            }
            .frame(width: Theme.wing)
            .animation(Theme.textSwap, value: state.task?.app?.bundleID)
            .animation(Theme.textSwap, value: state.isVoiceActive)
            .animation(Theme.textSwap, value: state.learning)
            .animation(Theme.textSwap, value: hub.music.playing)
        }
        .frame(width: state.collapsedSize.width, height: state.collapsedSize.height)
    }

    /// The left wing: what's happening, when it has a face (a call, the song's art), else the orb.
    @ViewBuilder private var leadingWing: some View {
        let live = hub.settings.liveActivities && !state.learning && !state.isVoiceActive && state.task == nil
        ZStack {
            if let job = hub.shelfActions.job {
                Image(systemName: job.title == "AirDrop" ? "dot.radiowaves.left.and.right"
                      : job.title.hasPrefix("Compress") ? "doc.zipper" : "arrow.triangle.2.circlepath")
                    .font(.system(size: 11.5, weight: .bold))
                    .foregroundStyle(Color(red: 0.4, green: 0.65, blue: 1.0))
                    .help("\(job.title) · \(job.detail)")
                    .transition(.opacity.combined(with: .scale(scale: 0.85)))
            } else if live, let call = ActivityCenter.shared.call {
                CallWing(since: call.since)
                    .transition(.opacity.combined(with: .scale(scale: 0.85)))
            } else if live, hub.music.playing, !NoticeWing.showing(hub.notices), let art = hub.music.artwork {
                Image(nsImage: art).resizable().scaledToFill()
                    .frame(width: 20, height: 20)
                    .clipShape(RoundedRectangle(cornerRadius: 5, style: .continuous))
                    .transition(.opacity.combined(with: .scale(scale: 0.85)))
            } else {
                BlobView(size: 20, state: state.blob, paused: state.expanded, level: state.micLevel)
                    .transition(.opacity)
            }
        }
        .animation(Theme.textSwap, value: ActivityCenter.shared.call?.app)
        .animation(Theme.textSwap, value: hub.shelfActions.job == nil)
        .animation(Theme.textSwap, value: hub.music.playing)
    }

    /// Keep-awake on the left of the closed notch, a running timer on the right (when the right wing is
    /// busy with something else).
    private func satellites(width: CGFloat, height: CGFloat) -> some View {
        let awake = KeepAwake.shared.isOn
        let timer = hub.timers.soonest ?? hub.timers.timers.first
        let rightBusy = hub.music.playing || ActivityCenter.shared.call != nil || NoticeWing.showing(hub.notices)
        return HStack(spacing: 0) {
            HStack(spacing: 6) {
                if FocusToggle.shared.isOn {
                    Satellite(tint: Color(red: 0.55, green: 0.45, blue: 1.0)) {
                        Image(systemName: "moon.fill").font(.system(size: 11, weight: .bold))
                            .foregroundStyle(Color(red: 0.62, green: 0.52, blue: 1.0))
                    }
                    .help("\(FocusToggle.shared.name) is on")
                    .transition(.scale(scale: 0.4).combined(with: .opacity))
                }
                if awake {
                    Satellite(tint: Glass.amber) {
                        Image(systemName: "cup.and.saucer.fill").font(.system(size: 11, weight: .bold)).foregroundStyle(Glass.amber)
                    }
                    .onTapGesture { KeepAwake.shared.stop() }
                    .help("High Alert is on. Click to let your Mac sleep")
                    .transition(.scale(scale: 0.4).combined(with: .opacity))
                }
            }
            .frame(width: 76, alignment: .trailing)
            Spacer().frame(width: width + 12)
            Group {
                if let timer, rightBusy {
                    Satellite(tint: Glass.amber) { TimerRing(timer: timer) }
                        .transition(.scale(scale: 0.4).combined(with: .opacity))
                }
            }
            .frame(width: 76, alignment: .leading)
        }
        .frame(height: height, alignment: .center)
        .offset(y: state.topInset)
        .animation(.spring(response: 0.4, dampingFraction: 0.65), value: awake)
        .animation(.spring(response: 0.4, dampingFraction: 0.65), value: FocusToggle.shared.isOn)
        .animation(.spring(response: 0.4, dampingFraction: 0.65), value: timer?.id)
    }

    // Expanded: one row below the hardware notch, everything on one center line:
    // [glass app icon]  what's happening / task label  ...  [blob]
    private var expandedContent: some View {
        VStack(spacing: 0) {
            agentRow
            if state.stepRows > 0, let task = state.task {
                StepList(steps: Array(task.steps.suffix(Theme.maxStepRows)))
                    .padding(.horizontal, 28)
                    .padding(.top, 2)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
        .frame(width: state.expandedSize.width, height: state.expandedSize.height, alignment: .top)
        .animation(Theme.textSwap, value: state.stepRows)
    }

    private var agentRow: some View {
        HStack(alignment: .center, spacing: 14) {
            if state.isVoiceActive {
                GlassTile(size: Theme.iconTile) {
                    LevelMeter(level: state.micLevel, height: 22, barWidth: 3.5)
                }
                .transition(.opacity.combined(with: .scale(scale: 0.9)))
            } else if state.learning {
                GlassTile(size: Theme.iconTile) { LearningDot(size: 14) }
                    .transition(.opacity.combined(with: .scale(scale: 0.9)))
            } else if let app = state.task?.app {
                GlassIconTile(icon: app.icon, size: Theme.iconTile)
                    .id(app.bundleID)
                    .transition(.opacity.combined(with: .scale(scale: 0.9)))
            }
            TimelineView(.periodic(from: .now, by: 1)) { ctx in
                let headline = state.headline(at: ctx.date)
                VStack(alignment: .leading, spacing: 3) {
                    if state.isVoiceActive {
                        // live transcript: grows in place, keeps the newest words visible
                        Text(Self.newestWords(headline, max: 64))
                            .font(.system(.title3, weight: .semibold))
                            .tracking(-0.35)
                            .foregroundStyle(Theme.textPrimary)
                            .lineLimit(2)
                    } else {
                        ThinkingText(base: headline, animated: state.isWorking)
                            .font(.system(.title3, weight: .semibold))
                            .tracking(-0.35)
                            .foregroundStyle(state.failed ? Glass.rose : Theme.textPrimary)   // errors read as errors
                            .lineLimit(1)
                            .id(headline)
                            .transition(.opacity)
                    }
                    if let sub = state.subtitle {
                        Text(sub)
                            .font(.system(.subheadline))
                            .tracking(-0.15)
                            .foregroundStyle(Theme.textMuted)
                            .lineLimit(1)
                            .id(sub)
                            .transition(.opacity)
                    }
                }
                .animation(state.isVoiceActive ? nil : Theme.textSwap, value: headline)
                .animation(Theme.textSwap, value: state.subtitle)
            }
            Spacer(minLength: 8)
            if state.learning {
                Button("Done") { hub.finishLearning() }
                    .buttonStyle(.rich(.emerald, size: .small))
                    .help("Stop recording and learn it (or say “done”)")
                    .transition(.opacity.combined(with: .scale(scale: 0.9)))
            } else {
                BlobView(size: 44, state: state.blob, paused: !state.expanded, level: state.micLevel)
            }
        }
        .animation(Theme.textSwap, value: state.task?.app?.bundleID)
        .animation(Theme.textSwap, value: state.isVoiceActive)
        .padding(.horizontal, 28)
        .padding(.top, state.collapsedSize.height)
        .frame(width: state.stepRows > 0 ? Theme.stepsWidth : Theme.expandedSize.width,
               height: Theme.expandedSize.height,
               alignment: .center)
    }
}

/// Autopilot's checklist, Droppy-style: done steps with a check, the one in hand with a moving arrow,
/// a failed one with a cross. Newest at the bottom.
struct StepList: View {
    let steps: [TaskStep]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
                HStack(spacing: 8) {
                    mark(step.state)
                        .frame(width: 14)
                    Text(step.text)
                        .font(.system(size: 12.5, weight: step.state == .active ? .semibold : .medium))
                        .tracking(-0.1)
                        .foregroundStyle(step.state == .active ? Theme.textPrimary
                                         : step.state == .failed ? Glass.rose : Theme.textMuted)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 0)
                }
                .frame(height: Theme.stepRow)
                .transition(.opacity.combined(with: .offset(y: 6)))
            }
        }
        .animation(.smooth(duration: 0.3), value: steps.map(\.text))
    }

    @ViewBuilder private func mark(_ state: TaskStepState) -> some View {
        switch state {
        case .done:
            Image(systemName: "checkmark").font(.system(size: 10, weight: .heavy)).foregroundStyle(Glass.accent)
        case .failed:
            Image(systemName: "xmark").font(.system(size: 10, weight: .heavy)).foregroundStyle(Glass.rose)
        case .active:
            TimelineView(.animation(minimumInterval: 1 / 20)) { ctx in
                Image(systemName: "play.fill")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(Glass.amber)
                    .offset(x: 1.5 * sin(ctx.date.timeIntervalSinceReferenceDate * 5))
            }
        case .pending:
            Circle().stroke(.white.opacity(0.3), lineWidth: 1.2).frame(width: 7, height: 7)
        }
    }
}

#Preview {
    let s = NotchState()
    s.hovering = true
    return NotchView(state: s, hub: HubModel(state: s, settings: HubSettings()))
        .frame(width: Theme.panelSize.width, height: Theme.panelSize.height)
        .background(.gray)
}

/// Pulsing red dot while Autm is watching you demonstrate a flow ("learn this").
struct LearningDot: View {
    let size: CGFloat
    @State private var on = false

    var body: some View {
        Circle()
            .fill(Color.red)
            .frame(width: size, height: size)
            .opacity(on ? 1 : 0.45)
            .animation(.easeInOut(duration: 0.8).repeatForever(autoreverses: true), value: on)
            .onAppear { on = true }
    }
}

/// The closed notch while Autm works: what kind of work, with an arc running around it; a check
/// or a mark when it ends.
struct WorkGlyph: View {
    let task: AgentTask

    var body: some View {
        ZStack {
            switch task.phase {
            case .working:
                TimelineView(.animation(minimumInterval: 1 / 30)) { ctx in
                    let t = ctx.date.timeIntervalSinceReferenceDate
                    Circle()
                        .trim(from: 0, to: 0.28)
                        .stroke(Glass.accent, style: StrokeStyle(lineWidth: 1.8, lineCap: .round))
                        .rotationEffect(.degrees(t.truncatingRemainder(dividingBy: 1) * 360))
                }
                Circle().stroke(.white.opacity(0.12), lineWidth: 1.8)
                icon
            case .done:
                Image(systemName: "checkmark")
                    .font(.system(size: 10, weight: .heavy))
                    .foregroundStyle(Glass.accent)
            case .failed:
                Image(systemName: "exclamationmark")
                    .font(.system(size: 11, weight: .heavy))
                    .foregroundStyle(Glass.rose)
            }
        }
        .frame(width: 20, height: 20)
        .animation(Theme.textSwap, value: kind)
        .help(task.activity ?? task.label)
    }

    /// What the work is, from the progress line ("Looking at your screen", "Typing", "Clicking Send").
    private var kind: String {
        let a = (task.activity ?? task.label).lowercased()
        let table: [(String, [String])] = [
            ("eye.fill", ["look", "reading it", "screen"]),
            ("pencil", ["writ", "compos", "draft", "words ready"]),
            ("keyboard", ["typ"]),
            ("magnifyingglass", ["search", "find"]),
            ("terminal.fill", ["running", "command", "terminal"]),
            ("music.note", ["play", "song", "music", "liked"]),
            ("cursorarrow.click.2", ["click", "press", "open", "select", "choos"]),
        ]
        return table.first { _, words in words.contains { a.contains($0) } }?.0 ?? "app"
    }

    @ViewBuilder private var icon: some View {
        if kind == "app", let app = task.app {
            Image(nsImage: app.icon).resizable().frame(width: 13, height: 13).id(app.bundleID)
        } else {
            Image(systemName: kind == "app" ? "sparkles" : kind)
                .font(.system(size: 8.5, weight: .bold))
                .foregroundStyle(.white)
                .id(kind)
                .transition(.opacity)
        }
    }
}
