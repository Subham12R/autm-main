import SwiftUI

/// Autm's mascot: a puffy cloud, blue at the top left through lavender to pink at the bottom, with two big
/// white eyes. One shape and one palette everywhere (notch, Home, onboarding, Settings, the cursor, the
/// menu bar, the app icon); scripts/brand.py draws the same geometry for the brand art.
///
/// Geometry is in units of the half-frame, center (0, 0), y down: the cloud spans about -0.98...0.98
/// across and -0.62...0.58 down, so it sits a little wide inside a square frame.
nonisolated enum Cloud {
    /// The bumps (center x, center y, radius) and the flat-bottomed body under them.
    static let puffs: [(x: Double, y: Double, r: Double)] = [
        (-0.50, -0.02, 0.38), (-0.04, -0.22, 0.42), (0.44, -0.06, 0.38), (0.70, 0.22, 0.27), (-0.72, 0.22, 0.27),
    ]
    static let body = (x: -0.96, y: -0.04, w: 1.92, h: 0.62, corner: 0.31)

    /// Eyes: centers, white size, pupil size; pupils look up to `gaze` units off center.
    static let eyes: [(x: Double, y: Double)] = [(-0.25, 0.16), (0.25, 0.16)]
    static let eyeRadius = (x: 0.165, y: 0.205)
    static let pupilRadius = 0.105
    static let gaze = 0.06

    // MARK: colors

    static let blue = Color(red: 0.42, green: 0.64, blue: 1.0)          // top left
    static let lavender = Color(red: 0.72, green: 0.64, blue: 1.0)
    static let pink = Color(red: 1.0, green: 0.62, blue: 0.82)          // bottom right
    static let deep = Color(red: 0.24, green: 0.16, blue: 0.48)         // shading and shadow
    static let ink = Color(red: 0.07, green: 0.06, blue: 0.12)          // pupils
    static let rose = Color(red: 1.0, green: 0.38, blue: 0.45)          // alarm tint

    /// The color that stands for the mascot (accents, the cursor ring).
    static let tint = lavender
    static let gradient = [blue, lavender, pink]

    /// The cloud's outline in `rect` (a square), scaled about its center: one path per puff plus the body,
    /// filled with the nonzero rule, so overlaps read as one shape.
    static func outline(in rect: CGRect, sx: Double = 1, sy: Double = 1, wobble: Double = 0, time: Double = 0) -> Path {
        let half = min(rect.width, rect.height) / 2
        let c = CGPoint(x: rect.midX, y: rect.midY)
        func pt(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: c.x + x * sx * half, y: c.y + y * sy * half) }
        var p = Path()
        for (i, b) in puffs.enumerated() {
            let r = b.r * (1 + wobble * 0.05 * sin(time * 2.6 + Double(i) * 1.7))
            let o = pt(b.x, b.y)
            p.addEllipse(in: CGRect(x: o.x - r * sx * half, y: o.y - r * sy * half, width: 2 * r * sx * half, height: 2 * r * sy * half))
        }
        let o = pt(body.x, body.y)
        p.addRoundedRect(in: CGRect(x: o.x, y: o.y, width: body.w * sx * half, height: body.h * sy * half),
                         cornerSize: CGSize(width: body.corner * sx * half, height: body.corner * sy * half),
                         style: .continuous)
        return p
    }
}
