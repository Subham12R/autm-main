import Foundation

/// The state table: each state is a pose as a function of time since it began.
/// Starting values; tune on the dev board.
enum BlobPoses {
    static func pose(_ state: BlobState, t: Double, style: AgentStyle) -> BlobPose {
        var p = base(style)
        switch state {
        case .idle:
            break

        case .listening:
            let pulse = 1 + 0.12 * sin(2 * .pi * t / 1.2)
            p.eyes = [eye(0.36 * pulse, 0.12, tilt: 0), eye(0.36 * pulse, 0.12, tilt: 0)]
            p.gaze.pitch += 6

        case .thinking:
            // body shrinks to a dot; two side dots; all three pulse in sequence
            p.sil = .circle(0.26 + 0.07 * bump(t, delay: 0.25))
            p.dots = [BlobPose.Dot(x: -0.6, r: 0.2 + 0.07 * bump(t, delay: 0)),
                      BlobPose.Dot(x: 0.6, r: 0.2 + 0.07 * bump(t, delay: 0.5)),
                      .hidden]
            p.eyeAlpha = 0

        case .wink:
            if t < 0.9 { p.eyes[0].open = 0.05; p.gaze.roll = 6 }

        case .happy:
            p.sil.sx = 1.05; p.sil.sy = 0.95
            p.eyes = [eye(0.22, 0.11, tilt: 14), eye(0.22, 0.11, tilt: -14)]
            p.gaze.pitch += 3
            p.scale = 1 + 0.05 * max(0, sin(2 * .pi * t / 0.9))

        case .done:
            p.scale = 1 + 0.15 * exp(-6 * t) * cos(11 * t)            // pop, then settle
            p.eyes = [eye(0.34, 0.11), eye(0.34, 0.11)]
            if t > 0.35 && t < 0.5 { p.eyes[0].open = 0.1; p.eyes[1].open = 0.1 }

        case .alert:
            // body becomes a tilted "!" bar, the dot sits below it along the tilt
            let tilt = (16 + 7 * sin(t * 17) * exp(-3.5 * t)) * .pi / 180
            let bob = sin(2 * .pi * t / 0.8) * 0.012
            let h = 0.34, r = 0.17, dotR = 0.15
            var bar = Silhouette.capsule(halfLength: h, radius: r)
            bar.rot = tilt; bar.cx = 0.13; bar.cy = -0.2 + bob
            let reach = h + r + 0.1 + dotR
            p.sil = bar
            p.dots = [BlobPose.Dot(x: bar.cx - sin(tilt) * reach, y: bar.cy + cos(tilt) * reach + bob * 2, r: dotR),
                      .hidden, .hidden]
            p.eyeAlpha = 0

        case .sleep:
            p.sil = .circle(0.72)
            p.eyes = [eye(0.30, 0.11, tilt: 0, open: 0.04), eye(0.30, 0.11, tilt: 0, open: 0.04)]
            p.gaze.pitch = -8
        }
        return p
    }

    private static func base(_ style: AgentStyle) -> BlobPose {
        // halve the agent's irregularity: still a pebble, but soft rather than lumpy
        BlobPose(sil: .pebble(style.radii.map { 1 - (1 - $0) * 0.5 }, scale: 0.8),
                 eyes: [eye(0.30, 0.11), eye(0.30, 0.11)])
    }

    private static func eye(_ h: Double, _ w: Double, tilt: Double = 8, open: Double = 1) -> BlobPose.Eye {
        BlobPose.Eye(w: w, h: h, tilt: tilt, open: open)
    }

    /// 0...1 bump once per 1.5 s cycle, offset by `delay`.
    private static func bump(_ t: Double, delay: Double) -> Double {
        let phase = ((t - delay) / 1.5).truncatingRemainder(dividingBy: 1)
        let p = phase < 0 ? phase + 1 : phase
        return p < 0.5 ? sin(.pi * p / 0.5) : 0
    }
}
