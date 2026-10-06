import Foundation

/// One frame of the orb, before idle life is added. Every pose has the same fields, so any two blend.
struct BlobPose {
    var energy: Double = 0.25        // 0 still ... 1 lively: swirl speed, core brightness, bloom
    var turbulence: Double = 0.3     // how much the inside churns
    var spin: Double = 0             // a bright arc sweeping the rim (thinking)
    var radius: Double = 0.66        // of the half-frame; the rest is bloom
    var glow: Double = 1             // 1 lit ... 0 dark (asleep)
    var alarm: Double = 0            // 0 its palette ... 1 rose
    var dx: Double = 0, dy: Double = 0   // nudge, in half-frames (shivers, bobs)

    static func lerp(_ a: BlobPose, _ b: BlobPose, _ t: Double) -> BlobPose {
        func m(_ x: Double, _ y: Double) -> Double { x + (y - x) * t }
        return BlobPose(energy: m(a.energy, b.energy), turbulence: m(a.turbulence, b.turbulence), spin: m(a.spin, b.spin),
                        radius: m(a.radius, b.radius), glow: m(a.glow, b.glow), alarm: m(a.alarm, b.alarm),
                        dx: m(a.dx, b.dx), dy: m(a.dy, b.dy))
    }
}
