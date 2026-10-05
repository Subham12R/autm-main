import Foundation

/// The state table: each state is an orb pose as a function of time since it began, and of the
/// voice level (0...1) while listening or speaking. Tune on the dev board.
enum BlobPoses {
    static func pose(_ state: BlobState, t: Double, level: Double = 0) -> BlobPose {
        var p = BlobPose()
        switch state {
        case .idle:
            break

        case .listening:
            // it leans in: brighter, and it swells with your voice
            let v = min(1, max(0, level))
            p.energy = 0.55 + 0.45 * v
            p.turbulence = 0.45 + 0.4 * v
            p.radius = 0.66 + 0.06 * v + 0.012 * sin(2 * .pi * t / 1.1)

        case .speaking:
            // its own voice: a syllable-like pulse when no level is given
            let v = level > 0.01 ? level : 0.5 + 0.5 * abs(sin(t * 9.1) * sin(t * 3.7 + 0.6))
            p.energy = 0.6 + 0.4 * v
            p.turbulence = 0.55
            p.radius = 0.65 + 0.07 * v

        case .thinking:
            p.energy = 0.75
            p.turbulence = 0.9
            p.spin = 1
            p.radius = 0.62 + 0.015 * sin(2 * .pi * t / 0.9)

        case .wink:
            p.energy = 0.5
            p.radius = 0.66 + 0.04 * exp(-5 * t) * sin(14 * t)

        case .happy:
            p.energy = 0.8
            p.turbulence = 0.5
            p.radius = 0.68 + 0.035 * max(0, sin(2 * .pi * t / 0.9))

        case .done:
            p.energy = 0.9 * exp(-1.5 * t) + 0.3
            p.radius = 0.66 + 0.1 * exp(-6 * t) * cos(11 * t)           // pop, then settle

        case .alert:
            p.alarm = 1
            p.energy = 0.7
            p.turbulence = 0.8
            p.dx = 0.05 * sin(t * 38) * exp(-3.5 * t)                    // a shiver, then still
            p.dy = 0.012 * sin(2 * .pi * t / 0.8)

        case .sleep:
            p.energy = 0.05
            p.turbulence = 0.15
            p.glow = 0.4
            p.radius = 0.6
        }
        return p
    }
}
