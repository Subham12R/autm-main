import Foundation

/// A small studio: a key light, a fill, a sky dome, a softbox and the key's window caught as clear-coat
/// reflections with Fresnel, a cool back light rimming the silhouette, and a filmic tone curve.
enum RobotLighting {
    static let key = Vec3(-0.5, -0.78, 0.62).normalized
    static let fill = Vec3(0.85, 0.15, 0.5).normalized
    static let back = Vec3(0.55, -0.55, -0.62).normalized
    static let half = Vec3(key.x, key.y, key.z + 1).normalized

    struct Material {
        var albedo: Vec3            // linear
        var f0: Double, metal: Double, spec: Double, shininess: Double, rim: Double

        static func shell(_ rgb: RGB8) -> Material {
            Material(albedo: rgb.linear, f0: 0.05, metal: 0.15, spec: 0.55, shininess: 70, rim: 0.9)
        }
        static func trim(_ rgb: RGB8) -> Material {
            Material(albedo: rgb.linear, f0: 0.2, metal: 0.65, spec: 0.8, shininess: 45, rim: 0.7)
        }
    }

    @inline(__always) static func smooth(_ a: Double, _ b: Double, _ x: Double) -> Double {
        let e = min(1, max(0, (x - a) / (b - a)))
        return e * e * (3 - 2 * e)
    }

    /// The room, as seen in a reflection along (x, y, z).
    private static func environment(_ x: Double, _ y: Double, _ z: Double) -> Double {
        let up = -y
        let sky = 0.05 + 0.12 * smooth(-0.25, 0.3, up)
        let softbox = 1.1 * smooth(0.42, 0.78, up) * smooth(-0.9, -0.2, z - 0.6 * abs(x))
        let window = 2.6 * smooth(0.86, 0.97, x * key.x + y * key.y + z * key.z)
        let side = 0.5 * smooth(0.6, 0.85, -x) * smooth(-0.35, 0.05, up) * (1 - smooth(0.2, 0.5, up))
        return sky + softbox + window + side
    }

    /// Linear color of a surface with normal (x, y, z) facing the viewer at +z.
    static func shade(_ m: Material, _ x: Double, _ y: Double, _ z: Double) -> Vec3 {
        let i = x * key.x + y * key.y + z * key.z
        let a = max(0, (i + 0.12) / 1.12)
        let r = max(0, x * fill.x + y * fill.y + z * fill.z)
        let l = 0.5 - 0.5 * y
        let h = max(0, z)
        let c = m.f0 + (1 - m.f0) * pow(1 - h, 5)
        let b = environment(2 * h * x, 2 * h * y, 2 * h * z - 1) * c
        let w = m.spec * pow(max(0, x * half.x + y * half.y + z * half.z), m.shininess)
        let k = max(0, x * back.x + y * back.y + z * back.z)
        let d = m.rim * k * k * pow(1 - h, 1.6)
        let light = 0.05 + 0.1 * l + 1.25 * a + 0.16 * r
        func channel(_ albedo: Double, _ tint: Double) -> Double {
            let u = 1 - m.metal + m.metal * albedo * 2.2
            return albedo * light * (1 - c * 0.6) + (b + w) * u + d * tint * (0.35 + albedo)
        }
        return Vec3(channel(m.albedo.x, 0.62), channel(m.albedo.y, 0.78), channel(m.albedo.z, 1))
    }

    /// Filmic tone curve to display sRGB, 0...1.
    @inline(__always) static func tone(_ n: Double) -> Double {
        let t = n * (2.51 * n + 0.03) / (n * (2.43 * n + 0.59) + 0.14)
        return (pow(min(1, max(0, t)), 1 / 2.2) * 255).rounded() / 255
    }
}

/// An sRGB color, 0...255 per channel.
struct RGB8: Equatable, Hashable {
    var r: Double, g: Double, b: Double

    init(_ r: Double, _ g: Double, _ b: Double) { self.r = r; self.g = g; self.b = b }

    init?(hex: String) {
        var s = hex.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("#") { s.removeFirst() }
        if s.count == 3 { s = s.map { "\($0)\($0)" }.joined() }
        guard s.count == 6, let v = UInt32(s, radix: 16) else { return nil }
        self.init(Double(v >> 16 & 255), Double(v >> 8 & 255), Double(v & 255))
    }

    var hex: String {
        String(format: "#%02x%02x%02x", Int(r.rounded()), Int(g.rounded()), Int(b.rounded()))
    }

    var linear: Vec3 { Vec3(pow(r / 255, 2.2), pow(g / 255, 2.2), pow(b / 255, 2.2)) }

    func mix(_ o: RGB8, _ t: Double) -> RGB8 { RGB8(r + (o.r - r) * t, g + (o.g - g) * t, b + (o.b - b) * t) }

    static let white = RGB8(255, 255, 255)
}
