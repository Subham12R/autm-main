import AppKit
import SwiftUI

/// Mascot renderer. A graphite head with a vivid, recessed screen for a face over a small dome of
/// shoulders, lit from above: the head casts a soft shadow, the screen sits in the shell.
/// Without an explicit `style` it draws in the color chosen in Settings. While it runs, its eyes
/// (and a little of its head) follow the mouse pointer anywhere on screen.
/// Each frame: pose for the current state, morphed from the previous state's last frame, plus idle
/// life. Eyes sit on a virtual sphere behind the screen, so gaze turns shift and foreshorten them.
struct BlobView: View {
    var style: AgentStyle?
    let size: CGFloat
    var state: BlobState = .idle
    var paused = false

    @State private var clock = Clock()
    @State private var anchor = ScreenAnchor()
    @AppStorage(AgentStyle.storageKey) private var chosen = AgentStyle.default.name

    /// Shell thickness around the screen, in units (1 = half the frame).
    private static let rim = 0.13

    var body: some View {
        // 30 fps while it moves; 12 fps once it has settled (idle breathing and blinks), so the
        // always-visible notch mascot costs little at rest
        TimelineView(Pace(clock: clock, paused: paused)) { ctx in
            let style = self.style ?? .named(chosen)
            let pose = clock.pose(for: state, style: style, at: ctx.date, cursor: anchor.cursorGaze())
            Canvas { gc, canvasSize in
                draw(pose, style: style, in: &gc, size: canvasSize)
            }
        }
        .frame(width: size, height: size)
        .background(AnchorView(anchor: anchor))
    }

    // MARK: Drawing

    private func draw(_ f: Frame, style: AgentStyle, in gc: inout GraphicsContext, size s: CGSize) {
        gc.clip(to: Path(CGRect(origin: .zero, size: s)))
        // the shoulders dissolve into whatever is behind, instead of ending in a hard edge
        gc.clipToLayer { fadeOut in
            fadeOut.fill(Path(CGRect(origin: .zero, size: s)), with: .linearGradient(
                Gradient(stops: [.init(color: .black, location: 0.82), .init(color: .black.opacity(0.45), location: 0.92),
                                 .init(color: .clear, location: 1)]),
                startPoint: .zero, endPoint: CGPoint(x: 0, y: s.height)))
        }
        let side = min(s.width, s.height)
        let p = f.pose
        let scale = p.scale * f.life.breath
        let unit = side / 2 * scale
        let center = CGPoint(x: s.width / 2 + f.life.driftX * side / 2,
                             y: s.height / 2 + f.life.driftY * side / 2)
        let faceCenter = CGPoint(x: center.x + p.sil.cx * unit, y: center.y + p.sil.cy * unit)
        let halfW = BlobPoses.faceHalfWidth * p.sil.sx, halfH = BlobPoses.faceHalfHeight * p.sil.sy
        let face = p.sil.path(unit: unit, center: center)
        let rimWidth = 2 * Self.rim * unit
        func at(_ dx: Double, _ dy: Double) -> CGPoint {
            CGPoint(x: faceCenter.x + dx * unit, y: faceCenter.y + dy * unit)
        }

        let rad = Double.pi / 180
        let yaw = (p.gaze.yaw + f.life.dYaw) * rad
        let pitch = (p.gaze.pitch + f.life.dPitch) * rad
        let roll = (p.gaze.roll + f.life.dRoll) * rad + p.sil.rot
        let sphere = 0.82 * p.sil.sx                      // eyes ride a sphere about the face's width

        // shoulders: a small dome under the head, lit from the upper left
        let chest = CGRect(x: center.x - 0.52 * unit, y: center.y + 0.58 * unit, width: 1.04 * unit, height: 1.24 * unit)
        gc.fill(Path(ellipseIn: chest),
                with: .radialGradient(Gradient(colors: [style.shellLit, style.shellDeep]),
                                      center: CGPoint(x: chest.midX - 0.2 * unit, y: chest.minY + 0.08 * unit),
                                      startRadius: 0, endRadius: 0.7 * unit))
        var chestLight = gc
        chestLight.clip(to: Path(ellipseIn: chest))
        // the screen's light spills onto the chest, in its color
        var spill = chestLight
        spill.opacity = 0.22 * p.glow
        spill.fill(Path(ellipseIn: chest),
                   with: .radialGradient(Gradient(colors: [style.face, .clear]), center: CGPoint(x: faceCenter.x, y: chest.minY),
                                         startRadius: 0, endRadius: 0.55 * unit))
        // and a soft rim light along the top of the shoulders
        chestLight.addFilter(.blur(radius: 0.03 * unit))
        chestLight.stroke(Path(ellipseIn: chest.insetBy(dx: 0.02 * unit, dy: 0.02 * unit)),
                          with: .color(style.shine.opacity(0.16)), lineWidth: 0.04 * unit)

        // head: side sensor pods, then the screen plus a rim stroked around it (a true offset, so the
        // corners stay round at any thickness), shaded top to bottom and casting a soft shadow
        let shellShade = GraphicsContext.Shading.linearGradient(
            Gradient(colors: [style.shellLit, style.shellDeep]),
            startPoint: at(0, -halfH - Self.rim), endPoint: at(0, halfH + Self.rim))
        gc.drawLayer { layer in
            layer.addFilter(.shadow(color: .black.opacity(0.5), radius: 0.05 * unit, x: 0, y: 0.04 * unit))
            layer.drawLayer { shell in
                var pods = shell
                pods.translateBy(x: faceCenter.x, y: faceCenter.y)
                pods.rotate(by: .radians(p.sil.rot))
                let outer = (halfW + Self.rim) * unit
                for x in [-outer - 0.05 * unit, outer - 0.04 * unit] {
                    let pod = CGRect(x: x, y: -0.13 * unit, width: 0.09 * unit, height: 0.26 * unit)
                    pods.fill(Path(roundedRect: pod, cornerRadius: 0.05 * unit), with: .color(style.shellDeep))
                }
                shell.fill(face, with: shellShade)
                shell.stroke(face, with: shellShade, style: StrokeStyle(lineWidth: rimWidth, lineJoin: .round))
            }
        }
        // a soft sheen along the top of the shell
        var sheen = gc
        sheen.clip(to: face.strokedPath(StrokeStyle(lineWidth: rimWidth, lineJoin: .round)))
        sheen.addFilter(.blur(radius: 0.04 * unit))
        sheen.fill(Path(ellipseIn: CGRect(x: faceCenter.x - 0.55 * unit, y: at(0, -halfH - Self.rim).y - 0.02 * unit,
                                          width: 1.1 * unit, height: 0.16 * unit)),
                   with: .color(style.shine.opacity(0.14)))

        // the screen: lit top to bottom, dimmed by `glow`, set into the shell (inner shadow at the top)
        var screen = gc
        screen.clip(to: face)
        screen.fill(face, with: .linearGradient(Gradient(colors: [style.face, style.faceDeep]),
                                                startPoint: at(0, -halfH), endPoint: at(0, halfH)))
        if p.glow < 0.99 { screen.fill(face, with: .color(style.shellDeep.opacity(1 - p.glow))) }
        screen.drawLayer { inset in
            inset.addFilter(.blur(radius: 0.05 * unit))
            inset.translateBy(x: 0, y: 0.04 * unit)
            inset.stroke(face, with: .color(style.shellDeep.opacity(0.35)), lineWidth: 0.1 * unit)
        }

        // everything below is lit on the screen, so it never spills onto the shell
        let ink = GraphicsContext.Shading.color(style.eyeColor)
        if p.eyeAlpha > 0.01 {
            for (i, eye) in p.eyes.enumerated() {
                let lon = yaw + (i == 0 ? -1 : 1) * p.split * rad
                let depth = cos(lon) * cos(pitch)
                guard depth > 0.05 else { continue }
                // position on the sphere, then roll around the face center
                let x0 = sin(lon) * cos(pitch) * sphere, y0 = -sin(pitch) * sphere
                let x = x0 * cos(roll) - y0 * sin(roll), y = x0 * sin(roll) + y0 * cos(roll)
                let w = max(eye.w * side * scale * cos(lon), 0.5)
                let h = max(eye.h * side * scale * cos(pitch) * eye.open * f.life.lid, w * 0.35, 0.6)

                var e = screen
                e.opacity = p.eyeAlpha * min(1, (depth - 0.05) / 0.15)
                e.translateBy(x: faceCenter.x + x * unit, y: faceCenter.y + y * unit)
                e.rotate(by: .radians(eye.tilt * rad + roll))
                let rect = CGRect(x: -w / 2, y: -h / 2, width: w, height: h)
                e.fill(Path(roundedRect: rect, cornerRadius: min(w, h) / 2), with: ink)
                if h > w * 1.2 {                                   // a catchlight, only while open
                    let d = w * 0.32
                    e.fill(Path(ellipseIn: CGRect(x: -w * 0.22, y: -h / 2 + w * 0.18, width: d, height: d)),
                           with: .color(style.shine.opacity(0.55)))
                }
            }
        }

        // mouth and screen marks turn with the head; the mouth also follows the gaze
        var marks = screen
        marks.translateBy(x: faceCenter.x, y: faceCenter.y)
        marks.rotate(by: .radians(roll))
        let m = p.mouth
        if m.w > 0.005 {
            let w = m.w * side * scale * cos(yaw), h = max(m.h * side * scale, 0.6)
            let mx = sin(yaw) * cos(pitch) * sphere * unit
            let my = (m.y - sin(pitch) * sphere) * unit
            marks.fill(Self.smile(width: w, height: h).offsetBy(dx: mx, dy: my), with: ink)
        }
        for d in p.dots where d.r > 0.005 {
            let r = d.r * unit, h = d.h * unit
            let rect = CGRect(x: d.x * unit - r, y: d.y * unit - r - h, width: 2 * r, height: 2 * (r + h))
            marks.fill(Path(roundedRect: rect, cornerRadius: r), with: ink)
        }

        // glass glare, upper left; it slides against the gaze, so the screen reads as curved glass
        var glare = screen
        glare.addFilter(.blur(radius: 0.03 * unit))
        glare.translateBy(x: faceCenter.x - (0.3 + sin(yaw) * 0.12) * unit, y: at(0, -halfH + 0.12).y)
        glare.rotate(by: .degrees(-12))
        glare.fill(Path(ellipseIn: CGRect(x: -0.22 * unit, y: -0.05 * unit, width: 0.44 * unit, height: 0.1 * unit)),
                   with: .color(style.shine.opacity(0.22 * p.glow)))
    }

    /// Flat top, round bottom, centered on the origin.
    private static func smile(width w: CGFloat, height h: CGFloat) -> Path {
        let c = min(h * 0.3, w * 0.2)                    // top corner rounding
        var p = Path()
        p.move(to: CGPoint(x: -w / 2, y: -h / 2 + c))
        p.addQuadCurve(to: CGPoint(x: -w / 2 + c, y: -h / 2), control: CGPoint(x: -w / 2, y: -h / 2))
        p.addLine(to: CGPoint(x: w / 2 - c, y: -h / 2))
        p.addQuadCurve(to: CGPoint(x: w / 2, y: -h / 2 + c), control: CGPoint(x: w / 2, y: -h / 2))
        p.addCurve(to: CGPoint(x: 0, y: h / 2),
                   control1: CGPoint(x: w / 2, y: h * 0.3), control2: CGPoint(x: w * 0.28, y: h / 2))
        p.addCurve(to: CGPoint(x: -w / 2, y: -h / 2 + c),
                   control1: CGPoint(x: -w * 0.28, y: h / 2), control2: CGPoint(x: -w / 2, y: h * 0.3))
        p.closeSubpath()
        return p
    }

    // MARK: Timing

    struct Frame {
        var pose: BlobPose
        var life: BlobLife
    }

    /// Tracks state changes and the last drawn pose (for morphing) without touching @State.
    final class Clock {
        private let born = Date()
        private let seed = Double.random(in: 0..<100)
        private var current: BlobState?
        private var enteredAt = Date()
        private var from: BlobPose?
        private var last: BlobPose?

        private var follow: (yaw: Double, pitch: Double) = (0, 0)
        private var lastTick: Date?
        /// Seconds until the next frame: short while anything is moving, long once it has settled.
        private(set) var interval: TimeInterval = 1.0 / 30

        /// `cursor`: gaze toward the mouse pointer (degrees), followed in states that look around.
        func pose(for state: BlobState, style: AgentStyle, at now: Date,
                  cursor: (yaw: Double, pitch: Double)? = nil) -> Frame {
            if state != current {
                from = last
                current = state
                enteredAt = now
            }
            let t = now.timeIntervalSince(enteredAt)
            var pose = BlobPoses.pose(state, t: t, style: style)
            if let from, t < state.morph {
                pose = BlobPose.lerp(from, pose, Self.easeOutBack(t / state.morph))
            }
            last = pose

            // ease toward the pointer (or back to center), so the eyes glide instead of snapping;
            // the head turns a little with them while the shoulders stay put
            let dt = min(0.1, max(0, now.timeIntervalSince(lastTick ?? now)))
            lastTick = now
            let ahead: (yaw: Double, pitch: Double) = (0, 0)
            let target = state.followsCursor ? (cursor ?? ahead) : ahead
            let k = 1 - exp(-dt * 7)
            follow.yaw += (target.yaw - follow.yaw) * k
            follow.pitch += (target.pitch - follow.pitch) * k
            pose.gaze.yaw += follow.yaw
            pose.gaze.pitch += follow.pitch
            pose.sil.cx += sin(follow.yaw * .pi / 180) * 0.08
            pose.sil.cy -= sin(follow.pitch * .pi / 180) * 0.05
            let settled = t >= state.morph && abs(target.yaw - follow.yaw) < 0.3 && abs(target.pitch - follow.pitch) < 0.3
            interval = settled && state.calm ? 1.0 / 12 : 1.0 / 30
            return Frame(pose: pose, life: .at(now.timeIntervalSince(born), seed: seed, state: state))
        }

        /// Slight overshoot so morphs feel springy.
        private static func easeOutBack(_ x: Double) -> Double {
            let c1 = 1.2, c3 = c1 + 1
            return 1 + c3 * pow(x - 1, 3) + c1 * pow(x - 1, 2)
        }
    }
}

// MARK: Pace

/// The mascot's frame clock: asks `Clock` how soon the next frame is needed, so a resting mascot
/// draws a fraction of the frames; in low-power timelines (window hidden), once a second.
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

/// Where the mascot sits on screen, so its eyes can follow the mouse pointer.
final class ScreenAnchor {
    weak var view: NSView?

    /// Points from the mascot at which the pointer counts as "far": past this the gaze barely grows.
    private static let reach = 420.0

    /// Gaze toward the pointer in degrees (yaw + right, pitch + up), or nil while not on screen.
    func cursorGaze() -> (yaw: Double, pitch: Double)? {
        guard let view, let window = view.window else { return nil }
        let frame = window.convertToScreen(view.convert(view.bounds, to: nil))
        let mouse = NSEvent.mouseLocation                      // screen coordinates, y up
        let deg = 180 / Double.pi
        let yaw = atan2(Double(mouse.x - frame.midX), Self.reach) * deg
        let pitch = atan2(Double(mouse.y - frame.midY), Self.reach) * deg
        return (max(-28, min(28, yaw)), max(-16, min(20, pitch)))
    }
}

/// An empty, click-through AppKit view that gives `ScreenAnchor` the mascot's place on screen.
private struct AnchorView: NSViewRepresentable {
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
