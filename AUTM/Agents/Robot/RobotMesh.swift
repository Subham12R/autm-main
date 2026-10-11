import Foundation

/// Quads with one normal each, built once per shape and level of detail.
struct RobotMesh {
    var pos: [Double]           // x, y, z per vertex
    var quads: [Int]            // four vertex indices per quad
    var normals: [Double]       // x, y, z per quad

    var vertexCount: Int { pos.count / 3 }
    var quadCount: Int { quads.count / 4 }

    /// `vertexNormals` per vertex; each quad gets the average of its four.
    init(pos: [Double], quads: [Int], vertexNormals n: [Double]) {
        self.pos = pos
        self.quads = quads
        var out = [Double](repeating: 0, count: quads.count / 4 * 3)
        for q in 0..<quads.count / 4 {
            var s = Vec3.zero
            for k in 0..<4 {
                let h = quads[q * 4 + k] * 3
                s += Vec3(n[h], n[h + 1], n[h + 2])
            }
            let u = s.normalized
            out[q * 3] = u.x; out[q * 3 + 1] = u.y; out[q * 3 + 2] = u.z
        }
        normals = out
    }

    /// A grid of `rows` × `cols` vertices, wrapping round in `cols`.
    static func grid(rows: Int, cols: Int) -> [Int] {
        var q: [Int] = []
        q.reserveCapacity((rows - 1) * cols * 4)
        for i in 0..<(rows - 1) {
            for a in 0..<cols {
                let r = (a + 1) % cols
                q += [i * cols + a, i * cols + r, (i + 1) * cols + r, (i + 1) * cols + a]
            }
        }
        return q
    }

    /// The shell: the outline swept back to front, with the rolled edge on both faces.
    static func body(_ shape: RobotShape, lod: RobotLOD) -> RobotMesh {
        let s = shape.r, e = RobotDims.bevel, o = shape.depth / 2, t = lod.profile
        var ring: [(Double, Double, Double, Double)] = []
        for c in shape.corners {
            let span = c.a1 - c.a0
            let f = max(2, Int((span / (.pi / 2) * Double(lod.perQuarter)).rounded(.up)))
            let last = span >= 2 * .pi - 1e-6 ? f - 1 : f
            for k in 0...last {
                let b = c.a0 + Double(k) / Double(f) * span
                ring.append((c.x, c.y, cos(b), sin(b)))
            }
        }
        var profile: [(z: Double, inset: Double, angle: Double)] = []
        for h in stride(from: t, through: 0, by: -1) {
            let c = Double(h) / Double(t) * (.pi / 2)
            profile.append((-o + e - e * sin(c), e * (1 - cos(c)), -c))
        }
        for h in 0...t {
            let c = Double(h) / Double(t) * (.pi / 2)
            profile.append((o - e + e * sin(c), e * (1 - cos(c)), c))
        }
        var pos: [Double] = [], nrm: [Double] = []
        pos.reserveCapacity(profile.count * ring.count * 3)
        nrm.reserveCapacity(profile.count * ring.count * 3)
        for (z, inset, a) in profile {
            for (x, y, nx, ny) in ring {
                pos += [x + (s - inset) * nx, y + (s - inset) * ny, z]
                nrm += [nx * cos(a), ny * cos(a), sin(a)]
            }
        }
        return RobotMesh(pos: pos, quads: grid(rows: profile.count, cols: ring.count), vertexNormals: nrm)
    }

    /// A lathed part: `profile` is (radius, height along `axis`) from `origin`.
    static func lathe(_ profile: [(Double, Double)], origin: Vec3, axis s: Vec3, segments e: Int) -> RobotMesh {
        let o: Vec3 = abs(s.y) > 0.9 ? Vec3(1, 0, 0) : Vec3(0, 1, 0)
        let cx: Double = s.y * o.z - s.z * o.y
        let cy: Double = s.z * o.x - s.x * o.z
        let cz: Double = s.x * o.y - s.y * o.x
        let i = Vec3(cx, cy, cz).normalized
        var pos: [Double] = [], nrm: [Double] = []
        for l in profile.indices {
            let (h, c) = profile[l]
            let f = profile[max(0, l - 1)], p = profile[min(profile.count - 1, l + 1)]
            let dx = p.0 - f.0, dy = p.1 - f.1
            let w = hypot(dx, dy) == 0 ? 1 : hypot(dx, dy)
            let k = dy / w, d = -dx / w
            for x in 0..<e {
                let m = Double(x) / Double(e) * 2 * .pi
                let dir: Vec3 = cos(m) * o + sin(m) * i
                let v: Vec3 = origin + s * c + h * dir
                pos += [v.x, v.y, v.z]
                let n: Vec3 = dir * k + s * d
                nrm += [n.x, n.y, n.z]
            }
        }
        return RobotMesh(pos: pos, quads: grid(rows: profile.count, cols: e), vertexNormals: nrm)
    }

    static let earProfile: [(Double, Double)] = [
        (0.06, -0.012), (0.068, 0), (0.074, 6e-3), (0.08, 0.018), (0.084, 0.032), (0.084, 0.048),
        (0.079, 0.06), (0.068, 0.07), (0.052, 0.077), (0.032, 0.081), (0.014, 0.083), (0, 0.0835),
    ]
    static let collarProfile: [(Double, Double)] = [
        (0.05, -0.012), (0.052, 6e-3), (0.05, 0.016), (0.042, 0.024), (0.026, 0.029), (0.014, 0.031), (0, 0.032),
    ]
}

/// How finely the meshes are cut: small heads (the notch) need far fewer quads.
struct RobotLOD: Hashable {
    let profile: Int            // steps round each rolled edge
    let perQuarter: Int         // ring steps per quarter turn of a corner
    let ear: Int
    let collar: Int

    static let full = RobotLOD(profile: 10, perQuarter: 14, ear: 36, collar: 16)
    static let medium = RobotLOD(profile: 6, perQuarter: 9, ear: 22, collar: 12)
    static let small = RobotLOD(profile: 4, perQuarter: 6, ear: 14, collar: 10)

    /// For `px` device pixels per model unit.
    static func forScale(_ px: Double) -> RobotLOD { px < 70 ? .small : px < 180 ? .medium : .full }
}

/// The meshes of one shape at one level of detail.
struct RobotMeshes {
    let body, earL, earR, collar: RobotMesh

    private static var cache: [String: RobotMeshes] = [:]

    static func of(_ shape: RobotShape, lod: RobotLOD) -> RobotMeshes {
        let key = "\(shape.kind.rawValue):\(lod.profile)"
        if let m = cache[key] { return m }
        let m = RobotMeshes(
            body: .body(shape, lod: lod),
            earL: .lathe(RobotMesh.earProfile, origin: Vec3(-shape.earX, RobotDims.earY, 0), axis: Vec3(-1, 0, 0), segments: lod.ear),
            earR: .lathe(RobotMesh.earProfile, origin: Vec3(shape.earX, RobotDims.earY, 0), axis: Vec3(1, 0, 0), segments: lod.ear),
            collar: .lathe(RobotMesh.collarProfile, origin: Vec3(0, -shape.hy, 0), axis: Vec3(0, -1, 0), segments: lod.collar))
        cache[key] = m
        return m
    }
}
