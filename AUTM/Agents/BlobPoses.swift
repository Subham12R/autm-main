import Foundation

/// The state table: each state is a pose as a function of time since it began.
/// The head stays put; the screen face does the expressing. Starting values; tune on the dev board.
enum BlobPoses {
    static func pose(_ state: BlobState, t: Double, style: AgentStyle) -> BlobPose {
        var p = base
        switch state {
        case .idle:
            break

        case .listening:
            let pulse = 1 + 0.12 * sin(2 * .pi * t / 1.2)
            p.eyes = [eye(0.17 * pulse, 0.1), eye(0.17 * pulse, 0.1)]
            p.mouth = mouth(0.06, 0.06)
            p.gaze.pitch += 6

        case .thinking:
            // the screen shows a typing indicator; the three dots pulse in sequence
            p.eyeAlpha = 0
            p.mouth = .hidden
            p.dots = (0..<3).map { i in
                BlobPose.Dot(x: 0.25 * Double(i - 1), y: 0.02, r: 0.06 + 0.03 * bump(t, delay: 0.25 * Double(i)))
            }

        case .wink:
            if t < 0.9 { p.eyes[0].open = 0.05; p.gaze.roll = 6; p.mouth = mouth(0.12, 0.05) }

        case .happy:
            p.sil.sx = 1.04; p.sil.sy = 0.95
            p.eyes = [eye(0.09, 0.1), eye(0.09, 0.1)]
            p.mouth = mouth(0.2, 0.1)
            p.gaze.pitch += 3
            p.scale = 1 + 0.05 * max(0, sin(2 * .pi * t / 0.9))

        case .done:
            p.scale = 1 + 0.12 * exp(-6 * t) * cos(11 * t)            // pop, then settle
            p.mouth = mouth(0.18, 0.09)
            if t > 0.35 && t < 0.5 { p.eyes[0].open = 0.1; p.eyes[1].open = 0.1 }

        case .alert:
            // the screen shows "!"; the head shakes once, then bobs
            p.sil.rot = 7 * sin(t * 17) * exp(-3.5 * t) * .pi / 180
            p.sil.cy += sin(2 * .pi * t / 0.8) * 0.012
            p.eyeAlpha = 0
            p.mouth = .hidden
            p.dots = [BlobPose.Dot(y: -0.08, r: 0.07, h: 0.1), BlobPose.Dot(y: 0.24, r: 0.07), .hidden]

        case .sleep:
            // head nods down, eyes shut, the screen dims
            p.sil.cy += 0.05
            p.eyes = [eye(0.15, 0.1, open: 0.04), eye(0.15, 0.1, open: 0.04)]
            p.mouth = mouth(0.06, 0.03)
            p.mouth.y = 0.18                                          // the downward gaze would push it off the screen
            p.gaze.pitch = -8
            p.glow = 0.45
        }
        return p
    }

    /// The screen's half-size in units. Wider than tall, like the notch; most of the frame is face.
    static let faceHalfWidth = 0.7, faceHalfHeight = 0.44

    /// Head centered; only a small dome of shoulders shows below it.
    private static let base: BlobPose = {
        var sil = Silhouette.screen(halfWidth: BlobPoses.faceHalfWidth, halfHeight: BlobPoses.faceHalfHeight, power: 3)
        sil.cy = 0.02
        return BlobPose(sil: sil, eyes: [BlobPoses.eye(0.15, 0.095), BlobPoses.eye(0.15, 0.095)],
                        mouth: BlobPoses.mouth(0.15, 0.065))
    }()

    private static func eye(_ h: Double, _ w: Double, tilt: Double = 0, open: Double = 1) -> BlobPose.Eye {
        BlobPose.Eye(w: w, h: h, tilt: tilt, open: open)
    }

    private static func mouth(_ w: Double, _ h: Double) -> BlobPose.Mouth {
        BlobPose.Mouth(w: w, h: h)
    }

    /// 0...1 bump once per 1.5 s cycle, offset by `delay`.
    private static func bump(_ t: Double, delay: Double) -> Double {
        let phase = ((t - delay) / 1.5).truncatingRemainder(dividingBy: 1)
        let p = phase < 0 ? phase + 1 : phase
        return p < 0.5 ? sin(.pi * p / 0.5) : 0
    }
}
