import Foundation

/// One frame of the cloud, before idle life is added. Every pose has the same fields, so any two blend.
struct BlobPose {
    var scale: Double = 1            // overall size
    var squash: Double = 0           // + wider and shorter (a happy bounce), - taller and narrower
    var dx: Double = 0, dy: Double = 0   // nudge, in half-frames (shivers, bobs)
    var lidL: Double = 1, lidR: Double = 1   // 1 open ... 0 shut
    var smile: Double = 0            // 0 round eyes ... 1 happy arcs (^ ^)
    var pupil: Double = 1            // pupil size
    var lookX: Double = 0, lookY: Double = 0     // a set gaze, -1...1 (thinking looks up)
    var look: Double = 0             // 0 the pupils follow the pointer ... 1 the set gaze
    var wobble: Double = 0           // the puffs breathing on their own (thinking, listening)
    var glow: Double = 1             // 1 lit ... 0.4 dim (asleep)
    var alarm: Double = 0            // 0 its colors ... 1 rose
    var zzz: Double = 0              // the little "z" while asleep

    static func lerp(_ a: BlobPose, _ b: BlobPose, _ t: Double) -> BlobPose {
        func m(_ x: Double, _ y: Double) -> Double { x + (y - x) * t }
        return BlobPose(scale: m(a.scale, b.scale), squash: m(a.squash, b.squash), dx: m(a.dx, b.dx), dy: m(a.dy, b.dy),
                        lidL: m(a.lidL, b.lidL), lidR: m(a.lidR, b.lidR), smile: m(a.smile, b.smile),
                        pupil: m(a.pupil, b.pupil), lookX: m(a.lookX, b.lookX), lookY: m(a.lookY, b.lookY),
                        look: m(a.look, b.look), wobble: m(a.wobble, b.wobble), glow: m(a.glow, b.glow),
                        alarm: m(a.alarm, b.alarm), zzz: m(a.zzz, b.zzz))
    }
}
