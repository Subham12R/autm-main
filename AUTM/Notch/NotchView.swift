import SwiftUI

struct NotchView: View {
    let state: NotchState

    var body: some View {
        let e = state.expanded
        let shown = state.revealed
        let size = e ? state.expandedSize : (shown ? state.collapsedSize : state.hiddenSize)
        let r = e ? Theme.expandedRadii : Theme.collapsedRadii
        let shape = NotchShape(topRadius: r.top, bottomRadius: r.bottom)

        ZStack(alignment: .top) {
            shape.fill(Theme.notchBlack)
            collapsedContent.opacity(e || !shown ? 0 : 1)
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
                } else {
                    expandedContent
                }
            }
            .opacity(e ? 1 : 0)
        }
        .frame(width: size.width, height: size.height, alignment: .top)
        .clipShape(shape)
        // reveal: grow out of the hardware notch, or slide down from the top edge without one
        .offset(y: shown || state.hasHardwareNotch ? 0 : -size.height - 2)
        .animation(Theme.reveal, value: shown)
        .animation(e ? Theme.open : Theme.close, value: e)
        // fixed window size; only the content above animates
        .frame(width: Theme.panelSize.width, height: Theme.panelSize.height, alignment: .top)
    }

    // Collapsed: target app icon in the left wing (while a task exists),
    // blob in the right wing; its own state shows working / done / failed.
    private var collapsedContent: some View {
        let notchWidth = state.collapsedSize.width - 2 * Theme.wing
        return HStack(spacing: 0) {
            ZStack {
                if state.learning {
                    LearningDot(size: 8)
                        .transition(.opacity)
                } else if state.isVoiceActive {
                    LevelMeter(level: state.micLevel, height: 12, barWidth: 2)
                        .transition(.opacity)
                } else if let app = state.task?.app {
                    Image(nsImage: app.icon)
                        .resizable()
                        .frame(width: 16, height: 16)
                        .id(app.bundleID)
                        .transition(.opacity)
                }
            }
            .frame(width: Theme.wing)
            .animation(Theme.textSwap, value: state.task?.app?.bundleID)
            .animation(Theme.textSwap, value: state.isVoiceActive)
            .animation(Theme.textSwap, value: state.learning)
            Spacer().frame(width: notchWidth)
            BlobView(style: state.agent, size: 20, state: state.blob, paused: state.expanded)
                .frame(width: Theme.wing)
        }
        .frame(width: state.collapsedSize.width, height: state.collapsedSize.height)
    }

    // Expanded: one row below the hardware notch, everything on one center line:
    // [glass app icon]  what's happening / task label  ...  [blob]
    private var expandedContent: some View {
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
                        Text(headline)
                            .font(.system(.title3, weight: .semibold))
                            .tracking(-0.35)
                            .foregroundStyle(Theme.textPrimary)
                            .lineLimit(2)
                            .truncationMode(.head)
                    } else {
                        ThinkingText(base: headline, animated: state.isWorking)
                            .font(.system(.title3, weight: .semibold))
                            .tracking(-0.35)
                            .foregroundStyle(Theme.textPrimary)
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
            BlobView(style: state.agent, size: 44, state: state.blob, paused: !state.expanded)
        }
        .animation(Theme.textSwap, value: state.task?.app?.bundleID)
        .animation(Theme.textSwap, value: state.isVoiceActive)
        .padding(.horizontal, 28)
        .padding(.top, state.collapsedSize.height)
        .frame(width: Theme.expandedSize.width,
               height: Theme.expandedSize.height,
               alignment: .center)
    }
}

#Preview {
    let s = NotchState()
    s.hovering = true
    return NotchView(state: s)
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
