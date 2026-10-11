import CoreGraphics
import Foundation

// The robot is a Swift port of robot-heads 0.3.0 by Fayaz Ahmed (MIT, https://github.com/fayazara/robot-heads):
// the same geometry, studio lighting, LED faces and spring motion, drawn with Core Graphics instead of a
// 2D canvas. See robot-heads-LICENSE.txt next to this file.

/// Proportions every head shares, in model units (a head is about one unit wide; y points down, z toward you).
enum RobotDims {
    static let bevel = 0.075          // radius of the rolled edge round the front and the back
    static let margin = 0.045         // the shell's rim round the screen
    static let gasket = 0.022         // then the rubber gasket
    static let recess = 0.03          // how far the glass sits behind the face
    static let earY = 0.03
    static let stem = 0.2             // the antenna's stem
    static let ball = 0.052           // and its bulb's radius

    static let plate = bevel
    static let hole = bevel + margin
    static let glass = bevel + margin + gasket
}

typealias Vec3 = SIMD3<Double>

extension Vec3 {
    var normalized: Vec3 {
        let l = (x * x + y * y + z * z).squareRoot()
        return l > 0 ? self / l : self
    }
    func dot(_ o: Vec3) -> Double { x * o.x + y * o.y + z * o.z }
}

/// Yaw, then pitch, then roll.
struct Rot3 {
    let m0, m1, m2, m3, m4, m5, m6, m7, m8: Double

    init(yaw: Double, pitch: Double, roll: Double) {
        let e = cos(yaw), o = sin(yaw), i = cos(pitch), a = sin(pitch), r = cos(roll), l = sin(roll)
        let h0 = e, h1 = o * a, h2 = o * i, h3 = 0.0, h4 = i, h5 = -a
        m0 = r * h0 - l * h3; m1 = r * h1 - l * h4; m2 = r * h2 - l * h5
        m3 = l * h0 + r * h3; m4 = l * h1 + r * h4; m5 = l * h2 + r * h5
        m6 = -o; m7 = e * a; m8 = e * i
    }

    @inline(__always) func apply(_ x: Double, _ y: Double, _ z: Double) -> Vec3 {
        Vec3(m0 * x + m1 * y + m2 * z, m3 * x + m4 * y + m5 * z, m6 * x + m7 * y + m8 * z)
    }
}

// MARK: Shapes

/// The head's outline, seen from the front.
enum RobotShapeKind: String, CaseIterable, Identifiable {
    case rectangle, square, circle, hexagon
    var id: String { rawValue }
    var title: String { rawValue.capitalized }
}

/// One outline: a convex polygon of corner centres grown by a corner radius, so one builder makes every shape.
final class RobotShape {
    struct Corner { let x, y, a0, a1: Double }
    struct Screw { let x, y, angle: Double }

    let kind: RobotShapeKind
    let r: Double                    // corner radius
    let depth: Double
    let corners: [Corner]
    let hx: Double, hy: Double       // half extents
    let pitch: Double                // LED spacing
    private(set) var earX = 0.0
    private(set) var screws: [Screw] = []      // on the face, halfway between the lip round the hole and the rolled edge
    private(set) var backScrews: [Screw] = []  // on the back, inside the panel line
    private let px: [Double], py: [Double]

    private static var cache: [RobotShapeKind: RobotShape] = [:]

    static func of(_ kind: RobotShapeKind) -> RobotShape {
        if let s = cache[kind] { return s }
        let s: RobotShape
        switch kind {
        case .rectangle:
            s = RobotShape(kind, [(-0.29, -0.17), (0.29, -0.17), (0.29, 0.17), (-0.29, 0.17)], r: 0.21, depth: 0.6,
                           screws: [45, 135], back: [-135, -45, 45, 135])
        case .square:
            s = RobotShape(kind, [(-0.22, -0.22), (0.22, -0.22), (0.22, 0.22), (-0.22, 0.22)], r: 0.2, depth: 0.6,
                           screws: [45, 135], back: [-135, -45, 45, 135])
        case .circle:
            s = RobotShape(kind, [(0, 0)], r: 0.46, depth: 0.56, screws: [45, 135], back: [-135, -45, 45, 135])
        case .hexagon:                                  // a nut, flat on top
            let pts: [(Double, Double)] = (0..<6).map { (i: Int) -> (Double, Double) in
                let a = Double(i) * Double.pi / 3
                return (0.35 * cos(a), 0.35 * sin(a))
            }
            s = RobotShape(kind, pts, r: 0.16, depth: 0.58, screws: [60, 120], back: [-120, -60, 60, 120])
        }
        cache[kind] = s
        return s
    }

    private init(_ kind: RobotShapeKind, _ centres: [(Double, Double)], r: Double, depth: Double,
                 screws: [Double], back: [Double]) {
        self.kind = kind
        self.r = r
        self.depth = depth
        let sorted = centres.sorted { atan2($0.1, $0.0) < atan2($1.1, $1.0) }
        px = sorted.map(\.0)
        py = sorted.map(\.1)
        let n = sorted.count
        var normals: [Double] = []
        for u in 0..<n {
            let a = sorted[u], b = sorted[(u + 1) % n]
            normals.append(atan2(-(b.0 - a.0), b.1 - a.1))
        }
        corners = (0..<n).map { v in
            if n == 1 { return Corner(x: sorted[v].0, y: sorted[v].1, a0: -.pi, a1: .pi) }
            let a0 = normals[(v - 1 + n) % n]
            var a1 = normals[v]
            while a1 < a0 { a1 += 2 * .pi }
            return Corner(x: sorted[v].0, y: sorted[v].1, a0: a0, a1: a1)
        }
        var mx = 0.0, my = 0.0
        for p in sorted {
            mx = max(mx, abs(p.0) + r)
            my = max(my, abs(p.1) + r)
        }
        hx = mx
        hy = my
        let gx = 2 * (mx - RobotDims.glass), gy = 2 * (my - RobotDims.glass)
        pitch = min(0.6 * gx / 14, 0.65 * gy / 10)

        var lo = 0.0, hi = mx + 0.1
        for _ in 0..<40 {
            let mid = (lo + hi) / 2
            if sd(mid, RobotDims.earY, 0) < 0 { lo = mid } else { hi = mid }
        }
        earX = lo - 8e-3
        self.screws = place(screws, inset: (RobotDims.hole - 0.018 + RobotDims.plate) / 2)
        backScrews = place(back, inset: RobotDims.plate + 0.07)
    }

    private func place(_ angles: [Double], inset: Double) -> [Screw] {
        angles.enumerated().map { i, deg in
            let t = deg * .pi / 180
            let c = corners.first { c in [t, t + 2 * .pi, t - 2 * .pi].contains { $0 >= c.a0 - 1e-6 && $0 <= c.a1 + 1e-6 } } ?? corners[0]
            return Screw(x: c.x + cos(t) * (r - inset), y: c.y + sin(t) * (r - inset), angle: 0.5 + Double(i) * 0.9)
        }
    }

    /// Signed distance to the outline shrunk by `inset` (negative inside).
    func sd(_ x: Double, _ y: Double, _ inset: Double) -> Double {
        polygonDistance(x, y) - (r - inset)
    }

    private func polygonDistance(_ u: Double, _ v: Double) -> Double {
        let n = px.count
        if n == 1 { return hypot(u - px[0], v - py[0]) }
        var best = Double.infinity, inside = true
        for t in 0..<n {
            let lx = px[t], ly = py[t], cx = px[(t + 1) % n], cy = py[(t + 1) % n]
            let s = cx - lx, d = cy - ly, vx = u - lx, vy = v - ly
            let w = max(0, min(1, (vx * s + vy * d) / (s * s + d * d)))
            best = min(best, hypot(vx - s * w, vy - d * w))
            if s * vy - d * vx < 0 { inside = false }
        }
        return inside ? -best : best
    }

    /// The outline shrunk by `inset`, in model units, mapped by `transform`.
    func path(inset: Double, _ transform: CGAffineTransform = .identity) -> CGPath {
        let a = max(5e-4, r - inset)
        let p = CGMutablePath()
        for (i, c) in corners.enumerated() {
            if i == 0 { p.move(to: CGPoint(x: c.x + a * cos(c.a0), y: c.y + a * sin(c.a0)), transform: transform) }
            p.addArc(center: CGPoint(x: c.x, y: c.y), radius: a, startAngle: c.a0, endAngle: c.a1, clockwise: false,
                     transform: transform)
        }
        p.closeSubpath()
        return p
    }
}
