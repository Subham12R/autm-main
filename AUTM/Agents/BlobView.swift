import AppKit
import SwiftUI

/// The agent: the cloud (`Cloud`). Each frame: the pose for the current state, morphed from the previous
/// state's last frame, plus idle life (blinks, breath, drift, a wandering gaze). Its pupils follow the mouse
/// pointer; `level` (0...1, the mic or its own voice) makes it swell while listening or speaking.
struct BlobView: View {
    let size: CGFloat
    var state: BlobState = .idle
    var paused = false
    var level: Double = 0
    var followsPointer = true            // false where there's no window (ImageRenderer snapshots)

    @State private var clock = Clock()
    @State private var anchor = ScreenAnchor()
    @Environment(\.settingsSnapshot) private var snapshot      // ImageRenderer can't draw the AppKit anchor
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        // 30 fps while it moves; 12 fps once it has settled at rest, so the always-visible notch cloud costs little
        TimelineView(Pace(clock: clock, paused: paused)) { ctx in
            let f = clock.frame(for: state, level: level, at: ctx.date, cursor: anchor.cursorLean(), still: reduceMotion)
            Canvas { g, canvas in
                CloudPainter.draw(in: &g, size: canvas, frame: f)
            }
        }
        .frame(width: size, height: size)
        .background { if followsPointer && !snapshot { AnchorView(anchor: anchor) } }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    // MARK: Timing

    struct Frame {
        var pose: BlobPose
        var life: BlobLife
        var lean: CGPoint                // where the pointer is, -1...1
        var time: Double                 // seconds since the view appeared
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
        /// Seconds until the next frame: short while anything is moving, long once it has settled.
        private(set) var interval: TimeInterval = 1.0 / 30

        func frame(for state: BlobState, level: Double, at now: Date, cursor: CGPoint?, still: Bool = false) -> Frame {
            if state != current {
                from = last
                current = state
                enteredAt = now
            }
            let t = now.timeIntervalSince(enteredAt)
            var pose = BlobPoses.pose(state, t: still ? max(t, state.morph) : t, level: level)
            if let from, t < state.morph, !still {
                pose = BlobPose.lerp(from, pose, Self.easeOutBack(t / state.morph))
            }
            if still {                                               // Reduce Motion: expressions, no bounce
                pose.dx = 0
                pose.dy = 0
                pose.wobble = 0
            }
            last = pose

            let dt = min(0.1, max(0, now.timeIntervalSince(lastTick ?? now)))
            lastTick = now
            let target = state.followsCursor ? (cursor ?? .zero) : .zero
            let k = 1 - exp(-dt * 6)
            lean.x += (target.x - lean.x) * k
            lean.y += (target.y - lean.y) * k
            let settled = t >= state.morph && abs(target.x - lean.x) < 0.02 && abs(target.y - lean.y) < 0.02
            interval = settled && state.calm ? 1.0 / 12 : 1.0 / 30
            var life = BlobLife.at(now.timeIntervalSince(born), seed: seed, state: state)
            if still { life.driftX = 0; life.driftY = 0; life.breath = 1 }
            return Frame(pose: pose, life: life, lean: lean, time: now.timeIntervalSince(born))
        }

        /// Slight overshoot so morphs feel springy.
        private static func easeOutBack(_ x: Double) -> Double {
            let c1 = 1.2, c3 = c1 + 1
            return 1 + c3 * pow(x - 1, 3) + c1 * pow(x - 1, 2)
        }
    }
}

// MARK: Drawing

/// Draws one frame of the cloud: a soft shadow, the gradient body with its sheen and shading, then the eyes.
enum CloudPainter {
    static func draw(in g: inout GraphicsContext, size: CGSize, frame f: BlobView.Frame) {
        let p = f.pose, life = f.life
        let side = min(size.width, size.height)
        let half = side / 2 * 0.94
        let breath = life.breath
        let sx = p.scale * (1 + p.squash * 0.6) * breath
        let sy = p.scale * (1 - p.squash) * breath
        // squash about the bottom, so a bounce lands
        let cx = size.width / 2 + (p.dx + life.driftX * 0.5) * half
        let cy = size.height / 2 + (p.dy + life.driftY * 0.5) * half + (1 - sy) * 0.58 * half
        let rect = CGRect(x: cx - half, y: cy - half, width: 2 * half, height: 2 * half)
        func pt(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: cx + x * sx * half, y: cy + y * sy * half) }
        let outline = Cloud.outline(in: rect, sx: sx, sy: sy, wobble: p.wobble, time: f.time)

        // shadow on the ground
        g.drawLayer { s in
            s.addFilter(.blur(radius: half * 0.08))
            let w = 1.25 * sx * half, h = 0.12 * half
            s.fill(Path(ellipseIn: CGRect(x: cx - w / 2, y: cy + 0.66 * half - h / 2, width: w, height: h)),
                   with: .color(Cloud.deep.opacity(0.22 * p.glow)))
        }

        // the body: blue -> lavender -> pink, gone rose when alarmed
        let colors = Cloud.gradient.map { mix($0, Cloud.rose, p.alarm) }
        g.fill(outline, with: .linearGradient(Gradient(colors: colors), startPoint: pt(-0.85, -0.7), endPoint: pt(0.85, 0.62)))
        g.drawLayer { s in
            s.clip(to: outline)
            // volume: a sheen at the top left, shade underneath
            s.fill(outline, with: .radialGradient(Gradient(colors: [.white.opacity(0.6), .white.opacity(0)]),
                                                  center: pt(-0.4, -0.42), startRadius: 0, endRadius: 0.95 * half))
            s.fill(outline, with: .linearGradient(Gradient(colors: [Cloud.deep.opacity(0), Cloud.deep.opacity(0.22)]),
                                                  startPoint: pt(0, 0.12), endPoint: pt(0, 0.6)))
            let glint = CGRect(x: pt(-0.62, -0.36).x, y: pt(-0.62, -0.36).y, width: 0.2 * sx * half, height: 0.1 * sy * half)
            s.fill(Path(ellipseIn: glint), with: .color(.white.opacity(0.65)))
            if p.glow < 1 { s.fill(outline, with: .color(Cloud.deep.opacity((1 - p.glow) * 0.55))) }
        }

        // the eyes
        let wander = CGPoint(x: life.dYaw / 30, y: life.dPitch / 30)
        let follow = CGPoint(x: f.lean.x * 0.9 + wander.x, y: f.lean.y * 0.9 + wander.y)
        let look = CGPoint(x: p.look * p.lookX + (1 - p.look) * follow.x, y: p.look * p.lookY + (1 - p.look) * follow.y)
        for (i, e) in Cloud.eyes.enumerated() {
            let open = max(0, min(1, (i == 0 ? p.lidL : p.lidR) * life.lid))
            let c = pt(e.x, e.y)
            let rx = Cloud.eyeRadius.x * sx * half, ry = Cloud.eyeRadius.y * sy * half
            let round = 1 - p.smile
            if round > 0.01 {
                var eye = g
                eye.opacity = round
                if open > 0.12 {
                    let white = Path(ellipseIn: CGRect(x: c.x - rx, y: c.y - ry * open, width: 2 * rx, height: 2 * ry * open))
                    eye.fill(white, with: .color(.white))
                    eye.clip(to: white)
                    let pr = Cloud.pupilRadius * p.pupil * min(sx, sy) * half
                    let gx = max(-1, min(1, look.x)) * Cloud.gaze * sx * half
                    let gy = max(-1, min(1, look.y)) * Cloud.gaze * sy * half
                    let pc = CGPoint(x: c.x + gx, y: c.y + gy + ry * (1 - open) * 0.3)
                    eye.fill(Path(ellipseIn: CGRect(x: pc.x - pr, y: pc.y - pr, width: 2 * pr, height: 2 * pr)), with: .color(Cloud.ink))
                    let hr = pr * 0.34
                    eye.fill(Path(ellipseIn: CGRect(x: pc.x - pr * 0.45 - hr, y: pc.y - pr * 0.5 - hr, width: 2 * hr, height: 2 * hr)),
                             with: .color(.white.opacity(0.95)))
                } else {                                             // shut: a soft downward curve
                    var lid = Path()
                    lid.move(to: CGPoint(x: c.x - rx * 0.85, y: c.y))
                    lid.addQuadCurve(to: CGPoint(x: c.x + rx * 0.85, y: c.y), control: CGPoint(x: c.x, y: c.y + ry * 0.55))
                    eye.stroke(lid, with: .color(Cloud.ink), style: StrokeStyle(lineWidth: max(1, 0.055 * half), lineCap: .round))
                }
            }
            if p.smile > 0.01 {                                      // happy: ^ ^
                var arc = Path()
                arc.move(to: CGPoint(x: c.x - rx * 0.9, y: c.y + ry * 0.25))
                arc.addQuadCurve(to: CGPoint(x: c.x + rx * 0.9, y: c.y + ry * 0.25), control: CGPoint(x: c.x, y: c.y - ry * 0.85))
                var happy = g
                happy.opacity = p.smile
                happy.stroke(arc, with: .color(Cloud.ink), style: StrokeStyle(lineWidth: max(1, 0.065 * half), lineCap: .round))
            }
        }

        // asleep: a small z drifting up
        if p.zzz > 0.01, side >= 28 {
            let phase = f.time.truncatingRemainder(dividingBy: 2.4) / 2.4
            var z = g
            z.opacity = p.zzz * sin(.pi * phase)
            z.draw(Text("z").font(.system(size: side * 0.2, weight: .heavy, design: .rounded)).foregroundStyle(Cloud.lavender),
                   at: CGPoint(x: cx + 0.7 * half, y: cy - (0.62 + 0.2 * phase) * half))
        }
    }

    private static func mix(_ a: Color, _ b: Color, _ t: Double) -> Color {
        guard t > 0.001 else { return a }
        let p = NSColor(a).usingColorSpace(.sRGB) ?? .white, q = NSColor(b).usingColorSpace(.sRGB) ?? .white
        let k = CGFloat(t)
        return Color(red: p.redComponent + (q.redComponent - p.redComponent) * k,
                     green: p.greenComponent + (q.greenComponent - p.greenComponent) * k,
                     blue: p.blueComponent + (q.blueComponent - p.blueComponent) * k)
    }
}

// MARK: Pace

/// The cloud's frame clock: asks `Clock` how soon the next frame is needed, so a resting cloud draws a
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

/// Where the cloud sits on screen, so its eyes can follow the mouse pointer.
final class ScreenAnchor {
    weak var view: NSView?

    /// Points from the cloud at which the pointer counts as "far".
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

/// An empty, click-through AppKit view that gives `ScreenAnchor` the cloud's place on screen.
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
