import Foundation

/// Everything needed to draw one frame of the mascot. All poses have the same shape
/// (64 radii, 2 eyes, 1 mouth, 3 dots), so any two can be blended element-wise.
struct BlobPose {
    struct Eye {
        var w: Double            // fraction of the frame
        var h: Double
        var tilt: Double = 0     // degrees
        var open: Double = 1     // 0 closed ... 1 open
    }

    struct Gaze {
        var yaw: Double = 0      // degrees, + looks right
        var pitch: Double = 4    // degrees, + looks up
        var roll: Double = 0     // degrees, clockwise
    }

    /// A small flat-topped smile below the eyes. w = 0 is hidden.
    struct Mouth {
        var w: Double = 0, h: Double = 0   // fraction of the frame
        var y: Double = 0.27               // units below the face center, gaze level
        static let hidden = Mouth()
    }

    /// A mark lit on the screen (thinking dots, the alert's "!"), in face units. r = 0 is hidden;
    /// h > 0 stretches it into a vertical capsule of that half-length.
    struct Dot {
        var x: Double = 0, y: Double = 0, r: Double = 0, h: Double = 0
        static let hidden = Dot()
    }

    var sil: Silhouette          // the face screen; the shell is drawn around it
    var eyes: [Eye]
    var gaze = Gaze()
    var split: Double = 24       // degrees between each eye and the face center
    var eyeAlpha: Double = 1
    var mouth = Mouth()
    var dots: [Dot] = [.hidden, .hidden, .hidden]
    var glow: Double = 1         // screen brightness: 1 lit ... 0 dark as the shell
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
            mouth: Mouth(w: m(a.mouth.w, b.mouth.w), h: m(a.mouth.h, b.mouth.h), y: m(a.mouth.y, b.mouth.y)),
            dots: zip(a.dots, b.dots).map { d, e in
                Dot(x: m(d.x, e.x), y: m(d.y, e.y), r: m(d.r, e.r), h: m(d.h, e.h))
            },
            glow: m(a.glow, b.glow),
            scale: m(a.scale, b.scale))
    }
}
