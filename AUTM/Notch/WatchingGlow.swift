import AppKit
import SwiftUI

/// While Autm is learning (watching you demonstrate), a soft animated glow runs around the edges of
/// every screen, brightest at the corners. Click-through, above everything, and left out of
/// screenshots (`sharingType = .none`) so it never ends up in what Autm records.
@MainActor
final class WatchingGlow {
    private let state: NotchState
    private var panels: [NSPanel] = []

    init(state: NotchState) {
        self.state = state
        track()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.rebuild() }
        }
    }

    private func track() {
        withObservationTracking { [weak self] in
            guard let self else { return }
            apply(state.learning)
        } onChange: { [weak self] in
            Task { @MainActor in self?.track() }
        }
    }

    private func apply(_ on: Bool) {
        if on, panels.isEmpty { rebuild() }
        for p in panels {
            p.orderFrontRegardless()
            (p.contentView as? NSHostingView<GlowEdges>)?.rootView = GlowEdges(visible: on)
        }
        if !on {
            let gone = panels
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) { [weak self] in   // after the fade
                guard let self, !self.state.learning else { return }
                gone.forEach { $0.orderOut(nil) }
                if self.panels == gone { self.panels = [] }
            }
        }
    }

    private func rebuild() {
        panels.forEach { $0.orderOut(nil) }
        panels = NSScreen.screens.map { screen in
            let p = NSPanel(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel],
                            backing: .buffered, defer: false)
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = false
            p.ignoresMouseEvents = true
            p.level = .screenSaver
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
            p.sharingType = .none
            let host = NSHostingView(rootView: GlowEdges(visible: false))
            host.sizingOptions = []                        // a fixed, full-screen window
            p.contentView = host
            p.setFrame(screen.frame, display: false)
            return p
        }
        if state.learning { apply(true) }
    }
}

/// The glow itself: a slowly turning ribbon of color along the screen's edge, a wide soft halo
/// inside a thin bright line, breathing gently.
struct GlowEdges: View {
    let visible: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var shown = false

    private static let colors: [Color] = [
        Color(red: 0.06, green: 0.73, blue: 0.51),      // emerald (Autm)
        Color(red: 0.20, green: 0.78, blue: 0.95),      // sky
        Color(red: 0.55, green: 0.42, blue: 0.98),      // violet
        Color(red: 0.98, green: 0.36, blue: 0.55),      // rose
        Color(red: 0.06, green: 0.73, blue: 0.51),
    ]

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: !visible || reduceMotion)) { ctx in
            let t = ctx.date.timeIntervalSinceReferenceDate
            let angle = Angle.degrees(reduceMotion ? 0 : (t * 24).truncatingRemainder(dividingBy: 360))
            let breathe = reduceMotion ? 1 : 0.85 + 0.15 * sin(t * 1.6)
            let gradient = AngularGradient(colors: Self.colors, center: .center, angle: angle)
            GeometryReader { g in
                let depth = min(g.size.width, g.size.height) * 0.075 * breathe      // how far the glow reaches in
                ZStack {
                    Rectangle().fill(gradient)
                        .mask(EdgeFade(depth: depth))
                        .opacity(0.85)
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(gradient, lineWidth: 3)
                        .opacity(0.9)
                }
            }
            .compositingGroup()
        }
        .opacity(shown ? 1 : 0)
        .ignoresSafeArea()
        .onAppear { withAnimation(.easeInOut(duration: 0.8)) { shown = visible } }
        .onChange(of: visible) { _, v in withAnimation(.easeInOut(duration: 0.8)) { shown = v } }
    }
}


/// Opaque at every edge, clear toward the middle: four edge gradients, so the corners (where two
/// overlap) glow the most.
private struct EdgeFade: View {
    let depth: CGFloat

    var body: some View {
        GeometryReader { g in
            let fade = { (start: UnitPoint, end: UnitPoint) in
                LinearGradient(stops: [.init(color: .black, location: 0), .init(color: .black.opacity(0.35), location: 0.35),
                                       .init(color: .clear, location: 1)], startPoint: start, endPoint: end)
            }
            ZStack {
                fade(.top, .bottom).frame(height: depth).frame(maxHeight: .infinity, alignment: .top)
                fade(.bottom, .top).frame(height: depth).frame(maxHeight: .infinity, alignment: .bottom)
                fade(.leading, .trailing).frame(width: depth).frame(maxWidth: .infinity, alignment: .leading)
                fade(.trailing, .leading).frame(width: depth).frame(maxWidth: .infinity, alignment: .trailing)
            }
            .frame(width: g.size.width, height: g.size.height)
        }
    }
}
