import SwiftUI

/// Mascot renderer. A dark head and shoulders with a lit, recessed screen for a face, shaded so it
/// reads as a small solid object: light from above, the head casting a shadow onto the shoulders.
/// Each frame: pose for the current state, morphed from the previous state's last frame, plus idle
/// life. Eyes sit on a virtual sphere behind the screen, so gaze turns shift and foreshorten them.
struct BlobView: View {
    let style: AgentStyle
    let size: CGFloat
    var state: BlobState = .idle
    var paused = false

    @State private var clock = Clock()

    /// Shell thickness around the screen, in units (1 = half the frame).
    private static let rim = 0.14

    var body: some View {
        // 30 fps is plenty for this motion and halves the cost
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: paused)) { ctx in
            let pose = clock.pose(for: state, style: style, at: ctx.date)
            Canvas { gc, canvasSize in
                draw(pose, in: &gc, size: canvasSize)
            }
        }
        .frame(width: size, height: size)
    }

    // MARK: Drawing

    private func draw(_ f: Frame, in gc: inout GraphicsContext, size s: CGSize) {
        gc.clip(to: Path(CGRect(origin: .zero, size: s)))        // shoulders end at the frame's bottom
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

        // shoulders, lit from the upper left, with a status light glowing in the screen's color
        let chest = CGRect(x: center.x - 0.72 * unit, y: center.y + 0.3 * unit, width: 1.44 * unit, height: 1.4 * unit)
        gc.fill(Path(ellipseIn: chest),
                with: .radialGradient(Gradient(colors: [style.shellLit, style.shellDeep]),
                                      center: CGPoint(x: chest.midX - 0.25 * unit, y: chest.minY + 0.1 * unit),
                                      startRadius: 0, endRadius: 0.95 * unit))
        let led = CGRect(x: center.x - 0.08 * unit, y: center.y + 0.66 * unit, width: 0.16 * unit, height: 0.06 * unit)
        var ledGlow = gc
        ledGlow.addFilter(.blur(radius: 0.05 * unit))
        ledGlow.opacity = 0.7 * p.glow
        ledGlow.fill(Path(roundedRect: led.insetBy(dx: -0.03 * unit, dy: -0.03 * unit), cornerRadius: 0.06 * unit),
                     with: .color(style.face))
        gc.fill(Path(roundedRect: led, cornerRadius: led.height / 2), with: .color(style.face.opacity(0.4 + 0.6 * p.glow)))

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
                for x in [-outer - 0.07 * unit, outer - 0.04 * unit] {
                    let pod = CGRect(x: x, y: -0.14 * unit, width: 0.11 * unit, height: 0.28 * unit)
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
                   with: .color(style.shine.opacity(0.22)))

        // the screen: lit top to bottom, dimmed by `glow`, set into the shell (inner shadow at the top)
        var screen = gc
        screen.clip(to: face)
        screen.fill(face, with: .linearGradient(Gradient(colors: [style.face, style.faceDeep]),
                                                startPoint: at(0, -halfH), endPoint: at(0, halfH)))
        if p.glow < 0.99 { screen.fill(face, with: .color(style.shellDeep.opacity(1 - p.glow))) }
        screen.drawLayer { inset in
            inset.addFilter(.blur(radius: 0.05 * unit))
            inset.translateBy(x: 0, y: 0.04 * unit)
            inset.stroke(face, with: .color(style.shellDeep.opacity(0.55)), lineWidth: 0.12 * unit)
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
                   with: .color(style.shine.opacity(0.3 * p.glow)))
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

        func pose(for state: BlobState, style: AgentStyle, at now: Date) -> Frame {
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
            return Frame(pose: pose, life: .at(now.timeIntervalSince(born), seed: seed, state: state))
        }

        /// Slight overshoot so morphs feel springy.
        private static func easeOutBack(_ x: Double) -> Double {
            let c1 = 1.2, c3 = c1 + 1
            return 1 + c3 * pow(x - 1, 3) + c1 * pow(x - 1, 2)
        }
    }
}
