import AppKit
import SwiftUI

/// The agent: the robot head (Robot/) or the living orb (Orb.metal), whichever Settings › Appearance
/// picked; an explicit `style` always draws the orb in that palette. Without one the orb uses the palette chosen in
/// Settings. Each frame: the pose for the current state, morphed from the previous state's last
/// frame, plus idle life (breath, drift). Its highlight leans toward the mouse pointer; `level`
/// (0...1, the mic or its own voice) makes it swell while listening or speaking.
struct BlobView: View {
    var style: AgentStyle?
    let size: CGFloat
    var state: BlobState = .idle
    var paused = false
    var level: Double = 0
    var followsPointer = true            // false where there's no window (ImageRenderer snapshots)

    @State private var clock = Clock()
    @State private var anchor = ScreenAnchor()
    @AppStorage(AgentStyle.storageKey) private var chosen = AgentStyle.default.name
    @AppStorage(Mascot.storageKey) private var mascot = Mascot.robot
    @Environment(\.settingsSnapshot) private var snapshot      // ImageRenderer can't draw the AppKit anchor

    var body: some View {
        if style == nil && mascot == .robot {
            RobotHeadView(size: size, mood: RobotMood(state), paused: paused, level: level, followsPointer: followsPointer)
        } else {
            orb
        }
    }

    private var orb: some View {
        // 30 fps while it moves; 12 fps once it has settled at rest, so the always-visible
        // notch orb costs little
        TimelineView(Pace(clock: clock, paused: paused)) { ctx in
            let style = self.style ?? .named(chosen)
            let f = clock.frame(for: state, level: level, at: ctx.date, cursor: anchor.cursorLean())
            let p = f.pose
            let palette = p.alarm > 0.01 ? Self.blend(style, .alarm, p.alarm) : (style.core, style.rim, style.deep)
            Rectangle()
                .fill(.black)
                .visualEffect { content, proxy in
                    content.colorEffect(ShaderLibrary.agentOrb(
                        .float2(proxy.size), .float(Float(f.time)),
                        .float(Float(p.energy)), .float(Float(p.turbulence)), .float(Float(p.spin)),
                        .float(Float(p.radius * f.life.breath)), .float2(Float(f.lean.x), Float(f.lean.y)),
                        .color(palette.0), .color(palette.1), .color(palette.2), .float(Float(p.glow))))
                }
                .offset(x: (p.dx + f.life.driftX * 0.5) * size / 2, y: (p.dy + f.life.driftY * 0.5) * size / 2)
        }
        .frame(width: size, height: size)
        .background { if followsPointer && !snapshot { AnchorView(anchor: anchor) } }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    /// Compile the orb's shader ahead of its first frame (at launch), so it never draws a placeholder.
    static func precompile() async throws {
        guard #available(macOS 15, *) else { return }
        let c = Color.white
        try await ShaderLibrary.agentOrb(.float2(1, 1), .float(0), .float(0), .float(0), .float(0), .float(0.6),
                                         .float2(0, 0), .color(c), .color(c), .color(c), .float(1))
            .compile(as: .colorEffect)
    }

    private static func blend(_ a: AgentStyle, _ b: AgentStyle, _ t: Double) -> (Color, Color, Color) {
        func mix(_ x: Color, _ y: Color) -> Color {
            let p = NSColor(x).usingColorSpace(.sRGB) ?? .white, q = NSColor(y).usingColorSpace(.sRGB) ?? .white
            let k = CGFloat(t)
            return Color(red: p.redComponent + (q.redComponent - p.redComponent) * k,
                         green: p.greenComponent + (q.greenComponent - p.greenComponent) * k,
                         blue: p.blueComponent + (q.blueComponent - p.blueComponent) * k)
        }
        return (mix(a.core, b.core), mix(a.rim, b.rim), mix(a.deep, b.deep))
    }

    // MARK: Timing

    struct Frame {
        var pose: BlobPose
        var life: BlobLife
        var lean: CGPoint                // highlight lean toward the pointer, -1...1
        var time: Double                 // shader time: runs faster while lively, so speed changes don't jump
    }

    /// Tracks state changes and the last drawn pose (for morphing) without touching @State.
    final class Clock {
        private let born = Date()
        private let seed = Double.random(in: 0..<100)
        private var current: BlobState?
        private var enteredAt = Date()
        private var from: BlobPose?
        private var last: BlobPose?
        private var lean = CGPoint.zero
        private var lastTick: Date?
        private var shaderTime = Double.random(in: 0..<50)
        /// Seconds until the next frame: short while anything is moving, long once it has settled.
        private(set) var interval: TimeInterval = 1.0 / 30

        func frame(for state: BlobState, level: Double, at now: Date, cursor: CGPoint?) -> Frame {
            if state != current {
                from = last
                current = state
                enteredAt = now
            }
            let t = now.timeIntervalSince(enteredAt)
            var pose = BlobPoses.pose(state, t: t, level: level)
            if let from, t < state.morph {
                pose = BlobPose.lerp(from, pose, Self.easeOutBack(t / state.morph))
            }
            last = pose

            let dt = min(0.1, max(0, now.timeIntervalSince(lastTick ?? now)))
            lastTick = now
            shaderTime += dt * (0.6 + 0.8 * pose.energy)
            let target = state.followsCursor ? (cursor ?? .zero) : .zero
            let k = 1 - exp(-dt * 5)
            lean.x += (target.x - lean.x) * k
            lean.y += (target.y - lean.y) * k
            let settled = t >= state.morph && abs(target.x - lean.x) < 0.02 && abs(target.y - lean.y) < 0.02
            interval = settled && state.calm ? 1.0 / 12 : 1.0 / 30
            return Frame(pose: pose, life: .at(now.timeIntervalSince(born), seed: seed, state: state),
                         lean: lean, time: shaderTime)
        }

        /// Slight overshoot so morphs feel springy.
        private static func easeOutBack(_ x: Double) -> Double {
            let c1 = 1.2, c3 = c1 + 1
            return 1 + c3 * pow(x - 1, 3) + c1 * pow(x - 1, 2)
        }
    }
}

// MARK: Pace

/// The orb's frame clock: asks `Clock` how soon the next frame is needed, so a resting orb draws a
/// fraction of the frames; in low-power timelines (window hidden), once a second.
private struct Pace: TimelineSchedule {
    let clock: BlobView.Clock
    let paused: Bool

    func entries(from start: Date, mode: TimelineScheduleMode) -> AnyIterator<Date> {
        var next: Date? = start
        return AnyIterator {
            guard let now = next else { return nil }
            next = paused ? nil : now.addingTimeInterval(mode == .lowFrequency ? 1 : clock.interval)
            return now
        }
    }
}

// MARK: Pointer

/// Where the orb sits on screen, so its highlight can lean toward the mouse pointer.
final class ScreenAnchor {
    weak var view: NSView?

    /// Points from the orb at which the pointer counts as "far".
    private static let reach = 420.0

    /// -1...1 toward the pointer (x right, y down), or nil while not on screen.
    func cursorLean() -> CGPoint? {
        guard let view, let window = view.window else { return nil }
        let frame = window.convertToScreen(view.convert(view.bounds, to: nil))
        let mouse = NSEvent.mouseLocation                      // screen coordinates, y up
        let x = atan2(Double(mouse.x - frame.midX), Self.reach) / (.pi / 2)
        let y = -atan2(Double(mouse.y - frame.midY), Self.reach) / (.pi / 2)
        return CGPoint(x: max(-1, min(1, x * 1.6)), y: max(-1, min(1, y * 1.6)))
    }

    /// Points from `point` (in the view, y down) to the pointer, x right and y down; nil while not on screen.
    func pointer(from point: CGPoint) -> CGPoint? {
        guard let view, let window = view.window else { return nil }
        let frame = window.convertToScreen(view.convert(view.bounds, to: nil))
        let mouse = NSEvent.mouseLocation                      // screen coordinates, y up
        return CGPoint(x: mouse.x - (frame.minX + point.x), y: (frame.maxY - point.y) - mouse.y)
    }
}

/// An empty, click-through AppKit view that gives `ScreenAnchor` the orb's place on screen.
struct AnchorView: NSViewRepresentable {
    let anchor: ScreenAnchor

    func makeNSView(context: Context) -> NSView {
        let view = ClickThrough()
        anchor.view = view
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        anchor.view = view
    }

    private final class ClickThrough: NSView {
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }
}
