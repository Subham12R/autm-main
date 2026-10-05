import AppKit
import SwiftUI

/// Shows that dictation is listening, in the style picked in Settings › Dictation: an Overlay pill or
/// a small Indicator, at the top or bottom of the active (or main) screen. The "Notch" style uses the
/// notch instead, so this window stays hidden. Click-through, never takes focus.
final class DictationIndicator {
    private var panel: NSPanel?
    private let size = CGSize(width: 460, height: 90)

    func start() {
        track()
    }

    /// Re-run `update` whenever something it reads changes.
    private func track() {
        withObservationTracking { update() } onChange: { [weak self] in
            DispatchQueue.main.async { self?.track() }
        }
    }

    private func update() {
        let s = DictationSettings.shared
        let live = DictationLive.shared
        let wanted = s.enabled && (s.previewing || (s.style != .notch &&
            (live.phase != .idle || s.visibility == .always)))
        _ = (s.display, s.position, s.style, s.theme, s.rightSide)       // re-place when these change
        guard wanted else {
            panel?.orderOut(nil)
            return
        }
        let p = panel ?? makePanel()
        panel = p
        place(p, settings: s)
        p.orderFrontRegardless()
    }

    private func makePanel() -> NSPanel {
        let p = NSPanel(contentRect: CGRect(origin: .zero, size: size), styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true
        p.level = .statusBar
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        let host = NSHostingView(rootView: DictationBadge())
        host.sizingOptions = []
        p.contentView = host
        return p
    }

    private func place(_ p: NSPanel, settings s: DictationSettings) {
        let mouse = NSEvent.mouseLocation
        let screen = s.display == .main ? NSScreen.screens.first
            : NSScreen.screens.first { $0.frame.contains(mouse) } ?? NSScreen.main
        guard let area = screen?.visibleFrame else { return }
        let y = s.position == .bottom ? area.minY + 18 : area.maxY - size.height - 6
        p.setFrame(CGRect(x: area.midX - size.width / 2, y: y, width: size.width, height: size.height), display: true)
    }
}

/// The indicator itself (also used as the preview in Settings).
struct DictationBadge: View {
    var forceStyle: DictationSettings.Style?
    private let s = DictationSettings.shared
    private let live = DictationLive.shared

    var body: some View {
        let style = forceStyle ?? (s.style == .notch ? .overlay : s.style)
        VStack {
            if s.position == .bottom { Spacer(minLength: 0) }
            Group {
                if style == .indicator { dot } else { pill }
            }
            .environment(\.colorScheme, s.theme == .light ? .light : .dark)
            if s.position == .top { Spacer(minLength: 0) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .animation(.spring(duration: 0.3), value: live.phase)
    }

    private var listening: Bool { live.phase == .listening || (live.phase == .idle && s.previewing) }

    private var pill: some View {
        HStack(spacing: 10) {
            status
            Text(caption)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(ink.opacity(live.text.isEmpty ? 0.6 : 0.95))
                .lineLimit(1)
                .truncationMode(.head)                      // the newest words stay visible
                .frame(maxWidth: 260, alignment: .leading)
            Spacer(minLength: 0)
            if s.rightSide == .waveform { Waveform(levels: live.levels, active: listening, ink: ink) }
            else { Elapsed(since: live.started, running: live.phase == .listening, ink: ink) }
        }
        .padding(.horizontal, 14)
        .frame(width: 380, height: 40)
        .background(backdrop(Capsule()))
    }

    private var dot: some View {
        ZStack {
            Circle().stroke(Color.red.opacity(listening ? 0.25 + live.level * 0.75 : 0), lineWidth: 3)
                .frame(width: 36, height: 36)
            status
        }
        .frame(width: 44, height: 44)
        .background(backdrop(Circle()))
    }

    @ViewBuilder private var status: some View {
        if live.phase == .finishing {
            ProgressView().controlSize(.small).tint(ink)
        } else {
            Image(systemName: "mic.fill")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(listening ? Color.red : ink.opacity(0.7))
        }
    }

    private var caption: String {
        if live.phase == .finishing { return s.mindCleanup ? "Cleaning up…" : "Typing…" }
        if !live.text.isEmpty { return live.text }
        if live.phase == .idle { return s.previewing ? "Dictation preview" : "Dictation ready" }
        return "Listening…"
    }

    private var ink: Color { s.theme == .light ? .black : .white }

    @ViewBuilder private func backdrop<S: Shape>(_ shape: S) -> some View {
        switch s.theme {
        case .classic: shape.fill(Color.black.opacity(0.92)).overlay(shape.stroke(.white.opacity(0.12), lineWidth: 1))
        case .glass: shape.fill(.ultraThinMaterial).overlay(shape.stroke(.white.opacity(0.25), lineWidth: 1))
        case .light: shape.fill(Color.white).overlay(shape.stroke(.black.opacity(0.08), lineWidth: 1))
                .shadow(color: .black.opacity(0.18), radius: 8, y: 2)
        }
    }
}

private struct Waveform: View {
    let levels: [Double]
    let active: Bool
    let ink: Color

    var body: some View {
        HStack(alignment: .center, spacing: 2) {
            ForEach(Array(levels.suffix(18).enumerated()), id: \.offset) { _, v in
                Capsule().fill(ink.opacity(active ? 0.85 : 0.35))
                    .frame(width: 2.5, height: max(3, CGFloat(active ? v : 0.1) * 22))
            }
        }
        .frame(height: 24)
        .animation(.linear(duration: 0.08), value: levels)
    }
}

private struct Elapsed: View {
    let since: Date
    let running: Bool
    let ink: Color

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            let t = Int(running ? ctx.date.timeIntervalSince(since) : 0)
            Text(String(format: "%d:%02d", t / 60, t % 60))
                .font(.system(size: 12.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(ink.opacity(0.8))
        }
    }
}
