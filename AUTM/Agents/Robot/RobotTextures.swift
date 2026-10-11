import CoreGraphics
import Foundation

/// Bitmaps drawn once per shape and size: the front and back plates' relief, the glass, the film grain.
struct RobotTextures {
    let front: CGImage          // the lip rolling into the screen hole, the gasket, its shadow on the glass, screws
    let back: CGImage           // the panel line, vents, screws
    let glass: CGImage          // vignette and soft reflections over the LEDs

    private static var cache: [String: RobotTextures] = [:]

    /// `px` is device pixels per model unit.
    static func of(_ shape: RobotShape, px: Double) -> RobotTextures {
        let key = "\(shape.kind.rawValue):\(Int(px.rounded()))"
        if let t = cache[key] { return t }
        if cache.count > 24 { cache.removeAll() }
        let screen = RobotScreen.half(shape)
        let t = RobotTextures(front: bakeFront(shape, px), back: bakeBack(shape, px),
                              glass: bakeGlass(screen.hx * 2 * px, screen.hy * 2 * px))
        cache[key] = t
        return t
    }

    static let grain: CGImage = {
        let n = 128
        return pixels(n, n) { buf, _, _ in
            for o in 0..<(n * n) {
                let a = UInt8((hash(o, 13) * 9).rounded())
                let v = hash(o, 7) > 0.5 ? a : 0                   // premultiplied white or black
                buf[o * 4] = v; buf[o * 4 + 1] = v; buf[o * 4 + 2] = v; buf[o * 4 + 3] = a
            }
        }
    }()

    // MARK: Relief

    /// Half the plate's size: the face inside the rolled edge.
    static func plateHalf(_ s: RobotShape) -> (hx: Double, hy: Double) { (s.hx - RobotDims.plate, s.hy - RobotDims.plate) }

    @inline(__always) static func hash(_ n: Int, _ t: Int) -> Double {
        var s = UInt32(truncatingIfNeeded: n) &* 374_761_393 &+ UInt32(truncatingIfNeeded: t) &* 668_265_263
        s = (s ^ (s >> 13)) &* 1_274_126_177
        return Double(s ^ (s >> 16)) / 4_294_967_296
    }

    /// Light (+) or shade (-) a relief normal gets from the key light, relative to a flat face.
    private static func lit(_ x: Double, _ y: Double, _ z: Double, _ e: Double = 0.55, _ o: Double = 36) -> Double {
        let l = (x * x + y * y + z * z).squareRoot()
        let n = Vec3(x / l, y / l, z / l), k = RobotLighting.key, h = RobotLighting.half
        let a = (n.dot(k) - k.z) * 0.95
        let r = e * pow(max(0, n.dot(h)), o)
        return a + r - e * pow(h.z, o)
    }

    private static func gradient(_ f: (Double, Double) -> Double, _ x: Double, _ y: Double) -> (Double, Double) {
        let dx = f(x + 15e-4, y) - f(x - 15e-4, y), dy = f(x, y + 15e-4) - f(x, y - 15e-4)
        let a = hypot(dx, dy) == 0 ? 1 : hypot(dx, dy)
        return (dx / a, dy / a)
    }

    private static func screw(_ x: Double, _ y: Double, _ s: RobotShape.Screw) -> Double? {
        let a = x - s.x, r = y - s.y, l = hypot(a, r), R = 0.013
        if l > R + 6e-3 { return nil }
        if l > R { return -0.5 * (1 - (l - R) / 6e-3) }
        let h = max(0, 1 - (l / R) * (l / R)).squareRoot() + 0.6
        var c = lit(a / R, r / R, h, 0.9, 30) * 1.3 + 0.08
        if abs(a * -sin(s.angle) + r * cos(s.angle)) < 26e-4 && l < R * 0.8 { c = -0.65 }    // the slot
        return c
    }

    /// A plate-sized bitmap: white where `f` > 0, black where < 0, alpha |f|, cut to the plate's outline.
    private static func relief(_ s: RobotShape, _ px: Double,
                               _ f: (_ x: Double, _ y: Double, _ col: Int, _ row: Int) -> Double) -> CGImage {
        let e = plateHalf(s)
        let w = max(1, Int((e.hx * 2 * px).rounded(.up))), h = max(1, Int((e.hy * 2 * px).rounded(.up)))
        let c = e.hx * 2 / Double(w)
        return pixels(w, h) { buf, _, _ in
            for row in 0..<h {
                let y = -e.hy + (Double(row) + 0.5) * c
                for col in 0..<w {
                    let x = -e.hx + (Double(col) + 0.5) * c
                    let k = min(1, max(0, 0.5 - s.sd(x, y, RobotDims.plate) / c))
                    if k <= 0 { continue }
                    let d = f(x, y, col, row)
                    let a = min(1, abs(d)) * k
                    let o = (row * w + col) * 4, v = UInt8((a * 255).rounded())
                    if d > 0 { buf[o] = v; buf[o + 1] = v; buf[o + 2] = v }
                    buf[o + 3] = v
                }
            }
        }
    }

    private static func bakeFront(_ s: RobotShape, _ px: Double) -> CGImage {
        let hole = { (x: Double, y: Double) in s.sd(x, y, RobotDims.hole) }
        let glass = { (x: Double, y: Double) in s.sd(x, y, RobotDims.glass) }
        let k = RobotLighting.key
        return relief(s, px) { a, r, col, row in
            let noise = (hash(col, row) - 0.5) * 0.07
            for sc in s.screws { if let m = screw(a, r, sc) { return m } }
            let p = hole(a, r)
            if p >= 0 {
                if p < 0.018 {                                  // the lip rolling into the hole
                    let (gx, gy) = gradient(hole, a, r), x = 1 - p / 0.018, m = x * x * 1.25
                    return lit(-gx * sin(m), -gy * sin(m), cos(m)) + noise
                }
                return noise
            }
            let g = glass(a, r)
            if g >= 0 {                                         // the rubber gasket
                let t = g / RobotDims.gasket, (gx, gy) = gradient(glass, a, r), m = (t - 0.45) * 2.2
                return lit(gx * sin(m), gy * sin(m), cos(m), 0.22, 14) * 0.7 + noise * 0.4
            }
            // the lip's shadow on the glass
            return -(0.5 * RobotLighting.smooth(-0.012, 0.012, glass(a - k.x * 0.05, r - k.y * 0.05)) + 0.32 * exp(g / 0.014))
        }
    }

    private static func bakeBack(_ s: RobotShape, _ px: Double) -> CGImage {
        let vents = [-0.12, -0.065, -0.01, 0.045, 0.1]
        let panel = { (x: Double, y: Double) in s.sd(x, y, RobotDims.plate + 0.04) }
        return relief(s, px) { i, a, col, row in
            let noise = (hash(col, row) - 0.5) * 0.07
            for sc in s.backScrews { if let m = screw(i, a, sc) { return m } }
            let f = panel(i, a)
            if abs(f) < 6e-3 {
                let (gx, gy) = gradient(panel, i, a), b = f / 6e-3 * 1.1
                return lit(-gx * sin(b), -gy * sin(b), cos(b)) * 0.9 - 0.18
            }
            for p in vents {
                let vent = { (w: Double, k: Double) in hypot(max(0, abs(w) - 0.196), k - p) - 0.014 }
                let b = vent(i, a)
                if b < 0 { return -0.72 - 0.15 * RobotLighting.smooth(-0.014, 0, -(a - p)) }
                if b < 0.01 {
                    let (gx, gy) = gradient(vent, i, a), d = (1 - b / 0.01) * (1 - b / 0.01) * 1.2
                    return lit(-gx * sin(d), -gy * sin(d), cos(d)) + noise
                }
            }
            return noise
        }
    }

    private static func bakeGlass(_ w: Double, _ h: Double) -> CGImage {
        draw(w, h) { cg, w, h in
            cg.radial([(0, 0, 0, 0, 0), (1, 0, 0, 0, 0.5)], CGPoint(x: w / 2, y: h / 2), min(w, h) * 0.3,
                      CGPoint(x: w / 2, y: h / 2), hypot(w, h) * 0.55)
            cg.linear([(0, 190, 210, 255, 0.09), (0.42, 190, 210, 255, 0.015), (0.43, 190, 210, 255, 0)],
                      CGPoint(x: 0, y: 0), CGPoint(x: 0, y: h))
            cg.saveGState()
            cg.translateBy(x: w * 0.3, y: h * 0.2)
            cg.scaleBy(x: 1, y: 0.45)
            cg.radial([(0, 255, 255, 255, 0.07), (1, 255, 255, 255, 0)], .zero, 0, .zero, w * 0.35)
            cg.restoreGState()
        }
    }

    // MARK: Bitmaps

    static let space = CGColorSpace(name: CGColorSpace.sRGB)!

    /// A premultiplied RGBA bitmap filled byte by byte (row 0 at the top).
    static func pixels(_ w: Int, _ h: Int, _ fill: (UnsafeMutablePointer<UInt8>, Int, Int) -> Void) -> CGImage {
        let buf = UnsafeMutablePointer<UInt8>.allocate(capacity: w * h * 4)
        buf.initialize(repeating: 0, count: w * h * 4)
        fill(buf, w, h)
        let data = Data(bytesNoCopy: buf, count: w * h * 4, deallocator: .custom { p, _ in p.deallocate() })
        let provider = CGDataProvider(data: data as CFData)!
        return CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4, space: space,
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                       provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)!
    }

    /// A bitmap context with y pointing down, `w` × `h` pixels.
    static func context(_ w: Int, _ h: Int) -> CGContext {
        let cg = CGContext(data: nil, width: max(1, w), height: max(1, h), bitsPerComponent: 8, bytesPerRow: 0, space: space,
                           bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        cg.translateBy(x: 0, y: CGFloat(max(1, h)))
        cg.scaleBy(x: 1, y: -1)
        return cg
    }

    static func draw(_ w: Double, _ h: Double, _ body: (CGContext, CGFloat, CGFloat) -> Void) -> CGImage {
        let W = max(1, Int(w.rounded(.up))), H = max(1, Int(h.rounded(.up)))
        let cg = context(W, H)
        body(cg, CGFloat(W), CGFloat(H))
        return cg.makeImage()!
    }
}

/// The screen's size: the glass, grown to hold the whole face, plus a margin of LEDs.
enum RobotScreen {
    static func glassHalf(_ s: RobotShape) -> (hx: Double, hy: Double) { (s.hx - RobotDims.glass, s.hy - RobotDims.glass) }

    static func half(_ s: RobotShape) -> (hx: Double, hy: Double) {
        let g = glassHalf(s)
        return (max(g.hx, Double(LEDGrid.faceCols) / 2 * s.pitch) + 0.035,
                max(g.hy, Double(LEDGrid.faceRows) / 2 * s.pitch) + 0.035)
    }
}

// MARK: Drawing helpers

extension CGContext {
    /// Stops are (location, r, g, b 0...255, alpha).
    private func gradient(_ stops: [(Double, Double, Double, Double, Double)]) -> CGGradient {
        var comps: [CGFloat] = [], locs: [CGFloat] = []
        for (l, r, g, b, a) in stops {
            comps += [r / 255, g / 255, b / 255, a]
            locs.append(l)
        }
        return CGGradient(colorSpace: RobotTextures.space, colorComponents: comps, locations: locs, count: stops.count)!
    }

    func radial(_ stops: [(Double, Double, Double, Double, Double)], _ c0: CGPoint, _ r0: Double, _ c1: CGPoint, _ r1: Double) {
        drawRadialGradient(gradient(stops), startCenter: c0, startRadius: r0, endCenter: c1, endRadius: r1,
                           options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
    }

    func linear(_ stops: [(Double, Double, Double, Double, Double)], _ p0: CGPoint, _ p1: CGPoint) {
        drawLinearGradient(gradient(stops), start: p0, end: p1, options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
    }

    /// Draws `image` the right way up into `rect` while y points down.
    func drawUpright(_ image: CGImage, in rect: CGRect) {
        saveGState()
        translateBy(x: rect.minX, y: rect.maxY)
        scaleBy(x: 1, y: -1)
        draw(image, in: CGRect(origin: .zero, size: rect.size))
        restoreGState()
    }
}
