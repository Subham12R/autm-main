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
    static let size = CGSize(width: 56, height: 56)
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
        return CGPoint(x: point.x - 6, y: height - point.y - size.height + 6)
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

/// The pointer itself: an arrow in the mascot's colors, a ripple on each action, a caret while typing.
struct AgentCursorView: View {
    let model: CursorModel
    var palette: String?                               // a fixed palette (UI audit); else the orb's
    @AppStorage(AgentStyle.storageKey) private var orb = AgentStyle.default.name
    @AppStorage(Mascot.storageKey) private var mascot = Mascot.robot
    var robot = SavedRobotLook()                       // not private: the UI audit builds this view with its memberwise init
    @State private var ripple = false

    var body: some View {
        let style = palette.map { AgentStyle.named($0) } ?? AgentStyle.current(mascot: mascot, orb: orb, robot: robot.value)
        ZStack(alignment: .topLeading) {
            Circle()
                .stroke(style.rim, lineWidth: 2)
                .frame(width: 26, height: 26)
                .scaleEffect(ripple ? 1.6 : 0.4)
                .opacity(ripple ? 0 : 0.9)
                .offset(x: -7, y: -7)
            CursorArrow()
                .fill(LinearGradient(colors: [style.core, style.rim], startPoint: .topLeading, endPoint: .bottomTrailing))
                .overlay(CursorArrow().stroke(.white.opacity(0.95), lineWidth: 1.4))
                .frame(width: 18, height: 24)
                .shadow(color: style.deep.opacity(0.6), radius: 4, y: 2)
            if model.kind == .type || model.kind == .key {
                Image(systemName: model.kind == .type ? "character.cursor.ibeam" : "keyboard")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(.white)
                    .padding(3)
                    .background(Circle().fill(style.rim))
                    .offset(x: 16, y: 20)
                    .transition(.scale.combined(with: .opacity))
            }
        }
        .frame(width: AgentCursor.size.width, height: AgentCursor.size.height, alignment: .topLeading)
        .padding(.leading, 6).padding(.top, 6)
        .onChange(of: model.pulse) { _, _ in
            ripple = false
            withAnimation(.easeOut(duration: 0.55)) { ripple = true }
        }
        .animation(.spring(duration: 0.25), value: model.kind == .type)
    }
}

/// The classic arrow, a little rounder.
struct CursorArrow: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        let w = r.width, h = r.height
        p.move(to: CGPoint(x: 0, y: 0))
        p.addLine(to: CGPoint(x: 0, y: h * 0.82))
        p.addLine(to: CGPoint(x: w * 0.30, y: h * 0.62))
        p.addLine(to: CGPoint(x: w * 0.52, y: h))
        p.addLine(to: CGPoint(x: w * 0.68, y: h * 0.93))
        p.addLine(to: CGPoint(x: w * 0.47, y: h * 0.56))
        p.addLine(to: CGPoint(x: w, y: h * 0.56))
        p.closeSubpath()
        return p
    }
}
