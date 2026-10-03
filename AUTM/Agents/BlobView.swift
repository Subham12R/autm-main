import SwiftUI

/// Mascot renderer. Each frame: pose for the current state, morphed from the previous
/// state's last frame, plus idle life; body and dots are merged (gooey), eyes sit on a
/// virtual sphere so gaze turns shift and foreshorten them.
struct BlobView: View {
    let style: AgentStyle
    let size: CGFloat
    var state: BlobState = .idle
    var paused = false

    @State private var clock = Clock()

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
        let side = min(s.width, s.height)
        let p = f.pose
        let scale = p.scale * f.life.breath
        let unit = side / 2 * scale
        let center = CGPoint(x: s.width / 2 + f.life.driftX * side / 2,
                             y: s.height / 2 + f.life.driftY * side / 2)

        let body = p.sil.path(unit: unit, center: center)
        let dots = p.dots.filter { $0.r > 0.005 }
        if dots.isEmpty {
            gc.fill(body, with: .color(style.color))           // nothing to merge: skip the costly layer
        } else {
            // body + dots in one layer: blur then alpha-threshold so they melt together
            gc.drawLayer { layer in
                layer.addFilter(.alphaThreshold(min: 0.5, color: style.color))
                layer.addFilter(.blur(radius: side * 0.035))
                layer.drawLayer { shapes in
                    shapes.fill(body, with: .color(style.color))
                    for d in dots {
                        let c = CGPoint(x: center.x + d.x * unit, y: center.y + d.y * unit)
                        let r = d.r * unit
                        shapes.fill(Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)),
                                    with: .color(style.color))
                    }
                }
            }
        }

        guard p.eyeAlpha > 0.01 else { return }
        let rad = Double.pi / 180
        let yaw = (p.gaze.yaw + f.life.dYaw) * rad
        let pitch = (p.gaze.pitch + f.life.dPitch) * rad
        let roll = (p.gaze.roll + f.life.dRoll) * rad
        let sphere = 0.8 * p.sil.sx                       // eyes ride a sphere the size of the body
        let faceCenter = CGPoint(x: center.x + p.sil.cx * unit, y: center.y + p.sil.cy * unit)

        for (i, eye) in p.eyes.enumerated() {
            let lon = yaw + (i == 0 ? -1 : 1) * p.split * rad
            let depth = cos(lon) * cos(pitch)
            guard depth > 0.05 else { continue }
            // position on the sphere, then roll around the face center
            let x0 = sin(lon) * cos(pitch) * sphere, y0 = -sin(pitch) * sphere
            let x = x0 * cos(roll) - y0 * sin(roll), y = x0 * sin(roll) + y0 * cos(roll)
            let w = max(eye.w * side * scale * cos(lon), 0.5)
            let h = max(eye.h * side * scale * cos(pitch) * eye.open * f.life.lid, w * 0.35, 0.6)

            var e = gc
            e.opacity = p.eyeAlpha * min(1, (depth - 0.05) / 0.15)
            e.translateBy(x: faceCenter.x + x * unit, y: faceCenter.y + y * unit)
            e.rotate(by: .radians(eye.tilt * rad + roll))
            let rect = CGRect(x: -w / 2, y: -h / 2, width: w, height: h)
            e.fill(Path(roundedRect: rect, cornerRadius: min(w, h) / 2), with: .color(style.eyeColor))
        }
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
