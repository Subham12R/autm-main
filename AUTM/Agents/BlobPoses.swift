import Foundation

/// The state table: each state is a cloud pose as a function of time since it began, and of the voice
/// level (0...1) while listening or speaking. Tune on the dev board.
enum BlobPoses {
    static func pose(_ state: BlobState, t: Double, level: Double = 0) -> BlobPose {
        var p = BlobPose()
        switch state {
        case .idle:
            break

        case .listening:
            // it leans in: eyes a touch wider, and it swells with your voice
            let v = min(1, max(0, level))
            p.scale = 1.02 + 0.06 * v
            p.squash = -0.02 - 0.03 * v
            p.pupil = 1.1
            p.wobble = 0.4 + 0.6 * v
            p.dy = -0.015 * sin(2 * .pi * t / 1.1)

        case .speaking:
            // its own voice: a syllable-like pulse when no level is given
            let v = level > 0.01 ? level : 0.5 + 0.5 * abs(sin(t * 9.1) * sin(t * 3.7 + 0.6))
            p.scale = 1.0 + 0.05 * v
            p.squash = 0.04 * v
            p.wobble = 0.5

        case .thinking:
            // eyes up and to the side, puffs churning
            p.look = 1
            p.lookX = 0.55 * sin(2 * .pi * t / 2.4)
            p.lookY = -0.8
            p.pupil = 0.9
            p.wobble = 1
            p.lidL = 0.8
            p.lidR = 0.8

        case .wink:
            p.lidR = max(0, 1 - 4 * sin(min(.pi, t * .pi / 0.6)))
            p.smile = 0.3
            p.squash = 0.04 * exp(-5 * t) * sin(14 * t)

        case .happy:
            p.smile = 1
            let hop = max(0, sin(2 * .pi * t / 0.8))
            p.dy = -0.08 * hop
            p.squash = 0.07 * (1 - hop) - 0.03 * hop          // squash on landing, stretch in the air

        case .done:
            p.smile = min(1, t * 4) * exp(-0.8 * t) + 0.2
            p.scale = 1 + 0.1 * exp(-6 * t) * cos(11 * t)       // pop, then settle
            p.squash = 0.05 * exp(-4 * t)

        case .alert:
            p.alarm = 1
            p.pupil = 0.7
            p.squash = -0.05
            p.dx = 0.05 * sin(t * 38) * exp(-3.5 * t)            // a shiver, then still
            p.dy = 0.012 * sin(2 * .pi * t / 0.8)

        case .sleep:
            p.lidL = 0
            p.lidR = 0
            p.glow = 0.55
            p.scale = 0.97
            p.squash = 0.03
            p.zzz = 1
        }
        return p
    }
}
