import SwiftUI

/// Face outline as `samples` radii around a center (clockwise from top), plus a transform.
/// Units: 1 = half the mascot's frame. Every silhouette has the same sample count, so any two morph.
struct Silhouette {
    static let samples = 64

    var radii: [Double]
    var rot: Double = 0                 // radians, clockwise
    var cx: Double = 0, cy: Double = 0  // offset (y down)
    var sx: Double = 1, sy: Double = 1

    /// The face screen: a superellipse (rounded rectangle with soft, continuous corners),
    /// half-width `a`, half-height `b`; higher `power` is squarer.
    static func screen(halfWidth a: Double, halfHeight b: Double, power n: Double = 3.6) -> Silhouette {
        let radii = (0..<samples).map { i -> Double in
            let t = Double(i) / Double(samples) * 2 * .pi
            return pow(pow(abs(sin(t) / a), n) + pow(abs(cos(t) / b), n), -1 / n)
        }
        return Silhouette(radii: radii)
    }

    static func lerp(_ a: Silhouette, _ b: Silhouette, _ t: Double) -> Silhouette {
        Silhouette(radii: zip(a.radii, b.radii).map { $0 + ($1 - $0) * t },
                   rot: a.rot + (b.rot - a.rot) * t,
                   cx: a.cx + (b.cx - a.cx) * t, cy: a.cy + (b.cy - a.cy) * t,
                   sx: a.sx + (b.sx - a.sx) * t, sy: a.sy + (b.sy - a.sy) * t)
    }

    /// Closed smooth path (Catmull-Rom through the samples), `unit` points per unit, around `center`.
    func path(unit: CGFloat, center: CGPoint) -> Path {
        let n = radii.count
        let cr = cos(rot), sr = sin(rot)
        let pts: [CGPoint] = (0..<n).map { i in
            let a = Double(i) / Double(n) * 2 * .pi
            let x = sin(a) * radii[i] * sx, y = -cos(a) * radii[i] * sy
            return CGPoint(x: center.x + CGFloat(x * cr - y * sr + cx) * unit,
                           y: center.y + CGFloat(x * sr + y * cr + cy) * unit)
        }
        var p = Path()
        p.move(to: pts[0])
        for i in 0..<n {
            let p0 = pts[(i - 1 + n) % n], p1 = pts[i]
            let p2 = pts[(i + 1) % n],     p3 = pts[(i + 2) % n]
            p.addCurve(to: p2,
                       control1: CGPoint(x: p1.x + (p2.x - p0.x) / 6, y: p1.y + (p2.y - p0.y) / 6),
                       control2: CGPoint(x: p2.x - (p3.x - p1.x) / 6, y: p2.y - (p3.y - p1.y) / 6))
        }
        p.closeSubpath()
        return p
    }
}
