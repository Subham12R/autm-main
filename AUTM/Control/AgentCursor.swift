import AppKit
import SwiftUI

/// Autm's own cursor (item 11): a second pointer in the orb's colors that glides to wherever Autm is about
/// to click, type or scroll, so you can see what it's doing. It's drawn in a tiny click-through window,
/// so it never catches your clicks, and your own mouse stays yours:
///   - presses go through accessibility (no pointer involved at all),
///   - when a click has to be posted at a point, your pointer is put back where it was right after.
/// Settings › Appearance › "Show Autm's cursor" (on by default). Hidden again after a moment of quiet.
@MainActor
final class AgentCursor {
    static let shared = AgentCursor()

    enum Kind { case click, type, key, scroll }

    nonisolated static let enabledKey = "AUTMAgentCursor"
    nonisolated static var enabled: Bool { UserDefaults.standard.object(forKey: enabledKey) as? Bool ?? true }

    private var panel: NSPanel?
    private let model = CursorModel()
    private var hide: Task<Void, Never>?
    static let size = CGSize(width: 40, height: 40)
    static let glide: Double = 0.22                 // seconds to travel; the action waits for it

    /// Show the cursor at `point` (accessibility/top-left screen coordinates) doing `kind`. Returns once
    /// it has arrived, so the action happens where you can see it.
    func show(at point: CGPoint, _ kind: Kind) async {
        guard Self.enabled else { return }
        let p = ensurePanel()
        let target = Self.origin(for: point)
        model.kind = kind
        model.pulse += 1
        if !p.isVisible {
            p.setFrameOrigin(target)
            p.alphaValue = 0
            p.orderFrontRegardless()
        }
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = Self.glide
            ctx.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            p.animator().setFrameOrigin(target)
            p.animator().alphaValue = 1
        }, completionHandler: nil)
        try? await Task.sleep(for: .seconds(Self.glide))
        hide?.cancel()
        hide = Task { [weak self] in
            try? await Task.sleep(for: .seconds(1.6))
            guard !Task.isCancelled, let p = self?.panel else { return }
            NSAnimationContext.runAnimationGroup({ $0.duration = 0.3; p.animator().alphaValue = 0 }, completionHandler: nil)
            try? await Task.sleep(for: .seconds(0.32))
            if !Task.isCancelled { p.orderOut(nil) }
        }
    }

    /// Top-left screen point -> the panel's bottom-left origin, with the arrow's tip on the point.
    static func origin(for point: CGPoint) -> CGPoint {
        let height = NSScreen.screens.first?.frame.height ?? 0
        return CGPoint(x: point.x - 4, y: height - point.y - size.height + 4)
    }

    private func ensurePanel() -> NSPanel {
        if let panel { return panel }
        let p = NSPanel(contentRect: CGRect(origin: .zero, size: Self.size), styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: true)
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true                  // click-through: it never takes your clicks
        p.level = .screenSaver
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        p.contentView = NSHostingView(rootView: AgentCursorView(model: model))
        panel = p
        return p
    }
}

@Observable
final class CursorModel {
    var kind: AgentCursor.Kind = .click
    var pulse = 0
}

/// The pointer itself: a small, sharp arrow in the mascot's colors with a soft glow, a quick ring on each
/// action, and a slim caret pill while typing.
struct AgentCursorView: View {
    let model: CursorModel
    var palette: String?                               // a fixed palette (UI audit); else the orb's
    @AppStorage(AgentStyle.storageKey) private var orb = AgentStyle.default.name
    @AppStorage(Mascot.storageKey) private var mascot = Mascot.robot
    private var robot = SavedRobotLook()
    @State private var ripple = false

    var body: some View {
        let style = palette.map { AgentStyle.named($0) } ?? AgentStyle.current(mascot: mascot, orb: orb, robot: robot.value)
        ZStack(alignment: .topLeading) {
            Circle()                                                   // the tap: a thin ring from the tip
                .stroke(style.rim.opacity(0.9), lineWidth: 1.2)
                .frame(width: 14, height: 14)
                .scaleEffect(ripple ? 1.7 : 0.3)
                .opacity(ripple ? 0 : 1)
                .offset(x: -7, y: -7)
            CursorArrow()
                .fill(LinearGradient(colors: [style.core, style.rim, style.deep], startPoint: .topLeading, endPoint: .bottomTrailing))
                .overlay(CursorArrow().stroke(.white.opacity(0.9), style: StrokeStyle(lineWidth: 0.9, lineJoin: .round)))
                .frame(width: 11, height: 15)
                .shadow(color: style.rim.opacity(0.75), radius: 4)            // glow
                .shadow(color: .black.opacity(0.35), radius: 1, y: 0.5)        // crisp edge on light pages
            if model.kind == .type || model.kind == .key {
                Capsule()
                    .fill(style.rim)
                    .overlay(Capsule().stroke(.white.opacity(0.8), lineWidth: 0.6))
                    .frame(width: model.kind == .type ? 2.5 : 8, height: model.kind == .type ? 11 : 2.5)
                    .shadow(color: style.rim.opacity(0.8), radius: 3)
                    .offset(x: 13, y: 12)
                    .transition(.scale.combined(with: .opacity))
            }
        }
        .frame(width: AgentCursor.size.width, height: AgentCursor.size.height, alignment: .topLeading)
        .padding(.leading, 4).padding(.top, 4)
        .onChange(of: model.pulse) { _, _ in
            ripple = false
            withAnimation(.easeOut(duration: 0.45)) { ripple = true }
        }
        .animation(.spring(duration: 0.22), value: model.kind == .type)
    }
}

/// A slim, slightly swept arrow (sharper than the system one).
struct CursorArrow: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        let w = r.width, h = r.height
        p.move(to: CGPoint(x: 0, y: 0))
        p.addLine(to: CGPoint(x: w * 0.06, y: h))
        p.addQuadCurve(to: CGPoint(x: w * 0.42, y: h * 0.66), control: CGPoint(x: w * 0.2, y: h * 0.78))
        p.addLine(to: CGPoint(x: w, y: h * 0.62))
        p.closeSubpath()
        return p
    }
}
