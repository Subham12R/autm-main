import Foundation

/// Everything needed to draw one frame of the blob. All poses have the same shape
/// (64 radii, 2 eyes, 3 dots), so any two can be blended element-wise.
struct BlobPose {
    struct Eye {
        var w: Double            // fraction of the frame
        var h: Double
        var tilt: Double = 8     // degrees
        var open: Double = 1     // 0 closed ... 1 open
    }

    struct Gaze {
        var yaw: Double = 0      // degrees, + looks right
        var pitch: Double = 4    // degrees, + looks up
        var roll: Double = 0     // degrees, clockwise
    }

    /// Extra blob merged into the body (thinking dots, the alert's dot). r = 0 is hidden.
    struct Dot {
        var x: Double = 0, y: Double = 0, r: Double = 0
        static let hidden = Dot()
    }

    var sil: Silhouette
    var eyes: [Eye]
    var gaze = Gaze()
    var split: Double = 18       // degrees between each eye and the face center
    var eyeAlpha: Double = 1
    var dots: [Dot] = [.hidden, .hidden, .hidden]
    var scale: Double = 1

    static func lerp(_ a: BlobPose, _ b: BlobPose, _ t: Double) -> BlobPose {
        func m(_ x: Double, _ y: Double) -> Double { x + (y - x) * t }
        return BlobPose(
            sil: .lerp(a.sil, b.sil, t),
            eyes: zip(a.eyes, b.eyes).map { e, f in
                Eye(w: m(e.w, f.w), h: m(e.h, f.h), tilt: m(e.tilt, f.tilt), open: m(e.open, f.open))
            },
            gaze: Gaze(yaw: m(a.gaze.yaw, b.gaze.yaw), pitch: m(a.gaze.pitch, b.gaze.pitch),
                       roll: m(a.gaze.roll, b.gaze.roll)),
            split: m(a.split, b.split),
            eyeAlpha: m(a.eyeAlpha, b.eyeAlpha),
            dots: zip(a.dots, b.dots).map { d, e in Dot(x: m(d.x, e.x), y: m(d.y, e.y), r: m(d.r, e.r)) },
            scale: m(a.scale, b.scale))
    }
}
