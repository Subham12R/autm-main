import SwiftUI

/// Body outline as `samples` radii around a center (clockwise from top), plus a transform.
/// Units: 1 = half the blob's frame. Every silhouette has the same sample count, so any two morph.
struct Silhouette {
    static let samples = 64

    var radii: [Double]
    var rot: Double = 0                 // radians, clockwise
    var cx: Double = 0, cy: Double = 0  // offset (y down)
    var sx: Double = 1, sy: Double = 1

    static func circle(_ r: Double) -> Silhouette {
        Silhouette(radii: Array(repeating: r, count: samples))
    }

    /// Smooth periodic resample of a few coarse radii (an agent's pebble), scaled to `scale`.
    static func pebble(_ coarse: [Double], scale: Double) -> Silhouette {
        let n = coarse.count
        guard n >= 3 else { return circle(scale) }
        let radii = (0..<samples).map { i -> Double in
            let u = Double(i) / Double(samples) * Double(n)
            let k = Int(u), f = u - Double(k)
            let p0 = coarse[(k - 1 + n) % n], p1 = coarse[k % n]
            let p2 = coarse[(k + 1) % n],     p3 = coarse[(k + 2) % n]
            let v = 0.5 * (2 * p1 + (p2 - p0) * f
                           + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f * f
                           + (3 * p1 - p0 - 3 * p2 + p3) * f * f * f)
            return v * scale
        }
        return Silhouette(radii: radii)
    }

    /// Vertical capsule centered on the origin: straight half-length `h`, end radius `r`.
    static func capsule(halfLength h: Double, radius r: Double) -> Silhouette {
        let radii = (0..<samples).map { i -> Double in
            let a = Double(i) / Double(samples) * 2 * .pi
            let dx = sin(a), dy = -cos(a)
            if abs(dx) > 1e-9 {
                let t = r / abs(dx)
                if abs(t * dy) <= h { return t }           // hits a straight side
            }
            let c = h * (dy < 0 ? -1 : 1)                  // hits an end cap
            let dc = dy * c
            return dc + sqrt(max(0, dc * dc - c * c + r * r))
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
