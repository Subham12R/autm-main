import CoreGraphics
import Foundation

/// Where the robot sits in its `box` × `box` frame. Hops, the antenna's glow and the floor shadow draw past
/// the box, so the canvas is padded round it (it overflows like a shadow; layout only sees the box).
struct RobotLayout {
    let box, padTop, padBottom, padSide: Double
    let unit: Double                 // points per model unit
    let cx, cy: Double               // the head's centre on the canvas

    var canvas: CGSize { CGSize(width: box + 2 * padSide, height: box + padTop + padBottom) }
    /// The head's centre relative to the box's top-left corner.
    var headInBox: CGPoint { CGPoint(x: box / 2, y: cy - padTop) }

    private static let antenna = 0.028 + RobotDims.stem + RobotDims.ball * 1.8, knob = 0.035, ear = 0.105
    private static let glow = 0.18, hop = 0.3, overshoot = 0.13, shadow = 0.22, side = 0.12, inset = 0.05

    init(_ shape: RobotShape, antenna on: Bool, box s: Double) {
        let e = on ? Self.antenna : Self.knob
        let o = 2 * shape.hy + e, i = 2 * (shape.earX + Self.ear), a = s * (1 - 2 * Self.inset)
        let r = min(a / o, a / i)
        let l = (s - o * r) / 2, h = l + (shape.hy + e) * r
        let c = (on ? Self.glow + Self.hop : Self.hop + Self.overshoot) * r
        let f = h + (shape.hy + Self.shadow) * r
        let p = s / 2 + (shape.earX + Self.ear + Self.side) * r
        box = s
        unit = r
        padTop = (max(0, c - l) + 1).rounded(.up)
        padBottom = (max(0, f - s) + 1).rounded(.up)
        padSide = (max(0, p - s) + 1).rounded(.up)
        cx = padSide + s / 2
        cy = padTop + h
    }
}

/// The robot's colors, as materials.
struct RobotPaint {
    let shell, trim: RobotLighting.Material
    let led: RGB8

    init(shell: RGB8, trim: RGB8, screen: RGB8) {
        self.shell = .shell(shell)
        self.trim = .trim(trim)
        led = screen
    }
}

/// Draws one head per frame. Keeps its screen bitmaps between frames; meshes and baked plates are shared.
final class RobotRenderer {
    private var key = ""
    private var grid = LEDGrid(cols: 0, rows: 0), gridPrev = LEDGrid(cols: 0, rows: 0)
    private var screen: CGContext?
    private var tiny: CGContext?, tinyHalf: CGContext?
    private var screenBase: CGImage?, ledKey = RGB8(-1, -1, -1)
    private var geo = (pitch: 0.0, x0: 0.0, y0: 0.0)
    private var proj: [Double] = []

    private func prepare(_ shape: RobotShape, px: Double, led: RGB8) {
        let k = "\(shape.kind.rawValue):\(Int(px.rounded()))"
        if k != key {
            key = k
            let s = RobotScreen.half(shape), g = RobotScreen.glassHalf(shape)
            let w = max(1, Int((s.hx * 2 * px).rounded(.up))), h = max(1, Int((s.hy * 2 * px).rounded(.up)))
            screen = RobotTextures.context(w, h)
            grid = LEDGrid(cols: Int((g.hx * 2 / shape.pitch).rounded(.up)), rows: Int((g.hy * 2 / shape.pitch).rounded(.up)))
            gridPrev = LEDGrid(cols: grid.cols, rows: grid.rows)
            tiny = RobotTextures.context(grid.cols, grid.rows)
            tinyHalf = RobotTextures.context((grid.cols + 1) / 2, (grid.rows + 1) / 2)
            let l = shape.pitch * px
            geo = (l, (Double(w) - l * Double(grid.cols)) / 2, (Double(h) - l * Double(grid.rows)) / 2)
            ledKey = RGB8(-1, -1, -1)
        }
        if led != ledKey, let screen {
            ledKey = led
            screenBase = Self.screenBase(Double(screen.width), Double(screen.height), geo.pitch, geo.x0, geo.y0, led)
        }
    }

    /// The dark glass with every LED's cell faintly visible.
    private static func screenBase(_ n: Double, _ t: Double, _ s: Double, _ e: Double, _ o: Double, _ led: RGB8) -> CGImage {
        RobotTextures.draw(n, t) { cg, w, h in
            cg.radial([(0, 0x11, 0x14, 0x17, 1), (1, 5, 6, 7, 1)], CGPoint(x: w * 0.5, y: h * 0.45), 0,
                      CGPoint(x: w * 0.5, y: h * 0.5), max(w, h) * 0.65)
            let cell = s * 0.8, c = (s - cell) / 2
            let p = -Int((e / s).rounded(.up)), M = Int(((n - e) / s).rounded(.up))
            let b = -Int((o / s).rounded(.up)), W = Int(((t - o) / s).rounded(.up))
            guard p < M, b < W else { return }
            cg.setFillColor(red: (60 + led.r * 0.12).rounded() / 255, green: (64 + led.g * 0.12).rounded() / 255,
                            blue: (70 + led.b * 0.12).rounded() / 255, alpha: 0.34)
            for k in b..<W { for d in p..<M { cg.fill(CGRect(x: e + Double(d) * s + c, y: o + Double(k) * s + c, width: cell, height: cell)) } }
            cg.setFillColor(red: 1, green: 1, blue: 1, alpha: 0.05)
            for k in b..<W {
                for d in p..<M { cg.fill(CGRect(x: e + Double(d) * s + c, y: o + Double(k) * s + c, width: cell, height: max(1, cell * 0.16))) }
            }
        }
    }

    // MARK: Screen

    /// This frame's LED matrix: the face, a glitch and cross-fade after a switch, and the power-on sweep.
    private func compose(_ motion: RobotMotion?, _ mood: RobotMood) {
        grid.clear()
        guard let t = motion else {
            RobotFaces.draw(mood, &grid, RobotFaceInput(time: 0.4))
            return
        }
        RobotFaces.draw(t.shown, &grid, t.face)
        let (cols, rows) = (grid.cols, grid.rows)
        if t.switched < 0.3 {
            gridPrev.clear()
            var f = t.face
            f.time += 10
            RobotFaces.draw(t.previous, &gridPrev, f)
            let l = t.switched / 0.3
            for h in grid.v.indices { grid.v[h] = grid.v[h] * l + gridPrev.v[h] * (1 - l) }
            if t.switched < 0.13 {
                let h = (t.time * 30).rounded(.down)
                for c in 0..<rows {
                    let f = Int(((sin(h * 12.9 + Double(c) * 78.2) * 0.5 + 0.5) * 3).rounded(.down)) - 1
                    if f == 0 { continue }
                    let row = Array(grid.v[(c * cols)..<((c + 1) * cols)])
                    for m in 0..<cols { grid.v[c * cols + m] = row[(m - f + cols) % cols] }
                }
                for c in grid.v.indices where sin(Double(c) * 91.7 + h * 3.1) > 0.93 { grid.v[c] = max(grid.v[c], 0.3) }
            }
        }
        if t.age < 0.55 {
            let r = RobotLighting.smooth(0.08, 0.5, t.age) * (Double(rows) / 2 + 0.5)
            for l in 0..<rows {
                let h = abs(Double(l) - Double(rows - 1) / 2)
                for c in 0..<cols {
                    let f = l * cols + c
                    if h > r { grid.v[f] = 0 } else if h > r - 1.2 { grid.v[f] = max(grid.v[f], 0.85 * (1 - t.age / 0.55)) }
                }
            }
        }
    }

    /// LEDs drawn crisp, then bloomed from a one-pixel-per-LED image scaled up smooth, under the glass.
    private func drawScreen(_ led: RGB8, glass: CGImage) -> CGImage? {
        guard let o = screen, let tiny, let tinyHalf, let screenBase else { return nil }
        let W = CGFloat(o.width), H = CGFloat(o.height)
        o.setBlendMode(.copy)
        o.drawUpright(screenBase, in: CGRect(x: 0, y: 0, width: W, height: H))
        o.setBlendMode(.normal)
        let (l, h, c) = geo, (cols, rows) = (grid.cols, grid.rows)
        let hot = led.mix(.white, 0.6), b = l * 0.8, w = (l - b) / 2
        for m in 0..<rows {
            for i in 0..<cols {
                let u = grid.v[m * cols + i]
                if u < 0.01 { continue }
                o.setFillColor(red: led.r.rounded() / 255, green: led.g.rounded() / 255, blue: led.b.rounded() / 255, alpha: min(1, u * 0.4))
                o.fill(CGRect(x: h + Double(i) * l + w * 0.4, y: c + Double(m) * l + w * 0.4, width: l - w * 0.8, height: l - w * 0.8))
                o.setFillColor(red: hot.r.rounded() / 255, green: hot.g.rounded() / 255, blue: hot.b.rounded() / 255, alpha: min(1, u))
                o.fill(CGRect(x: h + Double(i) * l + w, y: c + Double(m) * l + w, width: b, height: b))
            }
        }
        // the bloom
        if let d = tiny.data?.assumingMemoryBound(to: UInt8.self) {
            let stride = tiny.bytesPerRow
            for m in 0..<rows {
                for i in 0..<cols {
                    let a = min(1, grid.v[m * cols + i]), p = m * stride + i * 4
                    d[p] = UInt8((led.r * a).rounded()); d[p + 1] = UInt8((led.g * a).rounded())
                    d[p + 2] = UInt8((led.b * a).rounded()); d[p + 3] = UInt8((a * 255).rounded())
                }
            }
        }
        guard let small = tiny.makeImage() else { return nil }
        let hw = CGFloat(tinyHalf.width), hh = CGFloat(tinyHalf.height)
        tinyHalf.clear(CGRect(x: 0, y: 0, width: hw, height: hh))
        tinyHalf.interpolationQuality = .medium
        tinyHalf.drawUpright(small, in: CGRect(x: 0, y: 0, width: hw, height: hh))
        o.interpolationQuality = .medium
        o.setBlendMode(.plusLighter)
        o.setAlpha(0.7)
        o.drawUpright(small, in: CGRect(x: h, y: c, width: Double(cols) * l, height: Double(rows) * l))
        if let half = tinyHalf.makeImage() {
            o.setAlpha(0.65)
            o.drawUpright(half, in: CGRect(x: h - l, y: c - l, width: Double(cols + 2) * l, height: Double(rows + 2) * l))
        }
        o.setBlendMode(.normal)
        o.setAlpha(1)
        o.drawUpright(glass, in: CGRect(x: 0, y: 0, width: W, height: H))
        return o.makeImage()
    }

    // MARK: Frame

    /// Draw a frame into `cg` (y down, in points, the canvas of `layout`); `scale` is device pixels per point.
    func draw(_ cg: CGContext, layout L: RobotLayout, scale: Double, pose o: RobotPose, motion: RobotMotion?,
              mood: RobotMood, shape r: RobotShape, paint: RobotPaint, antenna: Bool, floorShadow: Bool) {
        let c = L.unit, px = c * scale
        let f = RobotTextures.plateHalf(r), p = RobotScreen.glassHalf(r), M = RobotScreen.half(r)
        let shown = motion?.shown ?? mood
        let look = RobotLight.of(shown)
        var led = look.screen.map { RGB8($0.0, $0.1, $0.2) } ?? paint.led
        if let t = motion, t.switched < 0.3 {
            let prev = RobotLight.of(t.previous).screen.map { RGB8($0.0, $0.1, $0.2) } ?? paint.led
            let m = prev.mix(led, t.switched / 0.3)
            led = RGB8(m.r.rounded(), m.g.rounded(), m.b.rounded())
        }
        prepare(r, px: px, led: led)
        let tex = RobotTextures.of(r, px: px)
        let meshes = RobotMeshes.of(r, lod: .forScale(px))

        let x = Rot3(yaw: o.yaw, pitch: o.pitch, roll: o.roll)
        let m = L.cx + o.x * c, I = L.cy, u = I - o.lift * c, v = u + r.hy * c
        @inline(__always) func A(_ px: Double, _ py: Double, _ pz: Double) -> Vec3 {
            let R = x.apply(px, py, pz)
            return Vec3(m + R.x * c * o.sx, v + (u + R.y * c - v) * o.sy, R.z)
        }
        /// Maps a plate at depth `z` (model units, y down) onto the canvas; `flip` mirrors it for the back.
        func plate(_ z: Double, _ flip: Bool) -> CGAffineTransform {
            let R = A(0, 0, z), E = A(flip ? -1 : 1, 0, z), Y = A(0, 1, z)
            return CGAffineTransform(a: E.x - R.x, b: E.y - R.y, c: Y.x - R.x, d: Y.y - R.y, tx: R.x, ty: R.y)
        }

        if floorShadow {
            let lift = max(0, o.lift), g = I + (r.hy + 0.11) * c, R = c * r.hx * (1 - lift * 0.9) * o.sx
            let E = 0.55 * max(0, 1 - lift * 1.6)
            if R > 0, E > 0 {
                cg.saveGState()
                cg.translateBy(x: L.cx + o.x * c, y: g)
                cg.scaleBy(x: 1, y: 0.16)
                cg.addEllipse(in: CGRect(x: -R, y: -R, width: 2 * R, height: 2 * R))
                cg.clip()
                cg.radial([(0, 0, 0, 0, E), (0.55, 0, 0, 0, E * 0.45), (1, 0, 0, 0, 0)], .zero, 0, .zero, R)
                cg.restoreGState()
            }
        }

        let lineWidth = max(0.6 / scale, c / 260)
        func mesh(_ g: RobotMesh, _ mat: RobotLighting.Material, sort: Bool = true) {
            let n = g.vertexCount
            if proj.count < n * 3 { proj = [Double](repeating: 0, count: n * 3) }
            for h in 0..<n {
                let q = A(g.pos[h * 3], g.pos[h * 3 + 1], g.pos[h * 3 + 2])
                proj[h * 3] = q.x; proj[h * 3 + 1] = q.y; proj[h * 3 + 2] = q.z
            }
            var order: [(Double, Int)] = []
            order.reserveCapacity(g.quadCount)
            for h in 0..<g.quadCount {
                if x.m6 * g.normals[h * 3] + x.m7 * g.normals[h * 3 + 1] + x.m8 * g.normals[h * 3 + 2] < -0.03 { continue }
                var depth = 0.0
                for k in 0..<4 { depth += proj[g.quads[h * 4 + k] * 3 + 2] }
                order.append((depth, h))
            }
            if sort { order.sort { $0.0 < $1.0 } }
            cg.setLineWidth(lineWidth)
            cg.setLineJoin(.round)
            for (_, h) in order {
                let nn = x.apply(g.normals[h * 3], g.normals[h * 3 + 1], g.normals[h * 3 + 2])
                let col = RobotLighting.shade(mat, nn.x, nn.y, nn.z)
                let (rr, gg, bb) = (RobotLighting.tone(col.x), RobotLighting.tone(col.y), RobotLighting.tone(col.z))
                cg.setFillColor(red: rr, green: gg, blue: bb, alpha: 1)
                cg.setStrokeColor(red: rr, green: gg, blue: bb, alpha: 1)
                cg.beginPath()
                for k in 0..<4 {
                    let e = g.quads[h * 4 + k] * 3
                    let pt = CGPoint(x: proj[e], y: proj[e + 1])
                    if k == 0 { cg.move(to: pt) } else { cg.addLine(to: pt) }
                }
                cg.closePath()
                cg.drawPath(using: .fillStroke)
            }
        }

        let earL = x.apply(-r.earX - 0.05, RobotDims.earY, 0).z, earR = x.apply(r.earX + 0.05, RobotDims.earY, 0).z
        let antennaBehind = x.apply(0, -r.hy, 0).z < -0.012
        let drawAntenna = {
            self.antenna(cg, A, c: c, scale: scale, pose: o, paint: paint, motion: motion, look: look,
                         collar: meshes.collar, rotation: x, stem: antenna, shape: r)
        }
        if antennaBehind { drawAntenna() }
        if earL < 0 { mesh(meshes.earL, paint.trim) }
        if earR < 0 { mesh(meshes.earR, paint.trim) }

        // the shell, the plate facing us, and film grain on both, as one layer
        let Z = x.m8, half = r.depth / 2
        let B: Double = abs(Z) > 5e-3 ? (Z > 0 ? 1 : -1) : 0
        cg.beginTransparencyLayer(auxiliaryInfo: nil)
        mesh(meshes.body, paint.shell)
        if B != 0 {
            let T = plate(B * half, B < 0)
            func color(_ ex: Double, _ ey: Double) -> Vec3 {
                let N = x.apply(ex * (B < 0 ? -1 : 1), ey, B).normalized
                let s = RobotLighting.shade(paint.shell, N.x, N.y, N.z)
                return Vec3(RobotLighting.tone(s.x) * 255, RobotLighting.tone(s.y) * 255, RobotLighting.tone(s.z) * 255)
            }
            let up = color(0, -0.17), mid = color(0, 0), down = color(0, 0.17)
            let left = color(-0.17, 0), right = color(0.17, 0)
            cg.saveGState()
            cg.concatenate(T)
            cg.addPath(r.path(inset: RobotDims.plate - 2e-3))
            cg.clip()
            cg.linear([(0, up.x, up.y, up.z, 1), (0.5, mid.x, mid.y, mid.z, 1), (1, down.x, down.y, down.z, 1)],
                      CGPoint(x: 0, y: -f.hy), CGPoint(x: 0, y: f.hy))
            cg.setAlpha(0.5)
            cg.linear([(0, left.x, left.y, left.z, 1), (0.5, mid.x, mid.y, mid.z, 1), (1, right.x, right.y, right.z, 1)],
                      CGPoint(x: -f.hx, y: 0), CGPoint(x: f.hx, y: 0))
            cg.restoreGState()
        }
        if px > 90 {
            cg.saveGState()
            cg.setBlendMode(.sourceAtop)
            let tile = 128 / scale
            cg.clip(to: CGRect(origin: .zero, size: L.canvas))
            cg.draw(RobotTextures.grain, in: CGRect(x: m, y: u, width: tile, height: tile), byTiling: true)
            cg.restoreGState()
        }
        cg.endTransparencyLayer()

        if B > 0 {
            let T = plate(half, false)
            cg.addPath(r.path(inset: RobotDims.hole, T))
            cg.setFillColor(red: 6 / 255, green: 7 / 255, blue: 9 / 255, alpha: 1)
            cg.fillPath()
            cg.saveGState()
            cg.addPath(r.path(inset: RobotDims.glass, T))
            cg.clip()
            compose(motion, mood)
            if let img = drawScreen(led, glass: tex.glass) {
                // the glass sits a little behind the bezel, so it slides against it as the head turns
                cg.saveGState()
                cg.concatenate(plate(half - RobotDims.recess, false))
                cg.interpolationQuality = .high
                cg.drawUpright(img, in: CGRect(x: -M.hx, y: -M.hy, width: M.hx * 2, height: M.hy * 2))
                cg.restoreGState()
            }
            let y = -0.05 - o.yaw * 0.9 + o.pitch * 0.5
            cg.concatenate(T)
            cg.clip(to: CGRect(x: -p.hx, y: -p.hy, width: p.hx * 2, height: p.hy * 2))
            cg.linear([(0, 255, 255, 255, 0), (0.36, 255, 255, 255, 0), (0.43, 220, 232, 255, 0.075), (0.5, 255, 255, 255, 0),
                       (0.58, 255, 255, 255, 0), (0.61, 220, 232, 255, 0.04), (0.65, 255, 255, 255, 0)],
                      CGPoint(x: -0.55 + y, y: -0.35), CGPoint(x: 0.15 + y, y: 0.35))
            cg.restoreGState()
            cg.saveGState()
            cg.concatenate(T)
            cg.interpolationQuality = .high
            cg.drawUpright(tex.front, in: CGRect(x: -f.hx, y: -f.hy, width: f.hx * 2, height: f.hy * 2))
            cg.restoreGState()
        } else if B < 0 {
            cg.saveGState()
            cg.concatenate(plate(-half, true))
            cg.drawUpright(tex.back, in: CGRect(x: -f.hx, y: -f.hy, width: f.hx * 2, height: f.hy * 2))
            cg.restoreGState()
        }
        if earL >= 0 { mesh(meshes.earL, paint.trim) }
        if earR >= 0 { mesh(meshes.earR, paint.trim) }
        if !antennaBehind { drawAntenna() }
    }

    /// The collar (always), then the stem, a damped spring that whips when the head hops, and a frosted
    /// bulb lit from inside in the mood's color.
    private func antenna(_ t: CGContext, _ A: (Double, Double, Double) -> Vec3, c e: Double, scale: Double, pose o: RobotPose,
                         paint: RobotPaint, motion a: RobotMotion?, look: RobotLight, collar h: RobotMesh, rotation f: Rot3,
                         stem on: Bool, shape: RobotShape) {
        var pts = [CGPoint](repeating: .zero, count: h.vertexCount)
        for y in 0..<h.vertexCount {
            let g = A(h.pos[y * 3], h.pos[y * 3 + 1], h.pos[y * 3 + 2])
            pts[y] = CGPoint(x: g.x, y: g.y)
        }
        t.setLineWidth(max(0.6 / scale, e / 260))
        for y in 0..<h.quadCount {
            let g = f.apply(h.normals[y * 3], h.normals[y * 3 + 1], h.normals[y * 3 + 2])
            if g.z < -0.03 { continue }
            let col = RobotLighting.shade(paint.trim, g.x, g.y, g.z)
            let (rr, gg, bb) = (RobotLighting.tone(col.x), RobotLighting.tone(col.y), RobotLighting.tone(col.z))
            t.setFillColor(red: rr, green: gg, blue: bb, alpha: 1)
            t.setStrokeColor(red: rr, green: gg, blue: bb, alpha: 1)
            t.beginPath()
            t.addLines(between: (0..<4).map { pts[h.quads[y * 4 + $0]] })
            t.closePath()
            t.drawPath(using: .fillStroke)
        }
        guard on else { return }

        let k = -shape.hy - 0.028, d = RobotDims.stem, ball = RobotDims.ball
        let I = Vec3(sin(o.antennaX), -cos(o.antennaX) * cos(o.antennaZ), sin(o.antennaZ))
        let u = A(0, k, 0), v = A(0, k - d * 0.55, 0), tip = A(I.x * d, k + I.y * d, I.z * d)
        let reach = d + ball * 0.8
        let P = A(I.x * reach, k + I.y * reach, I.z * reach)
        func stem() {
            t.beginPath()
            t.move(to: CGPoint(x: u.x, y: u.y))
            t.addQuadCurve(to: CGPoint(x: tip.x, y: tip.y), control: CGPoint(x: v.x, y: v.y))
        }
        t.setLineCap(.round)
        stem(); t.setLineWidth(e * 0.02); t.setStrokeColor(red: 74 / 255, green: 82 / 255, blue: 96 / 255, alpha: 1); t.strokePath()
        stem(); t.setLineWidth(e * 9e-3); t.setStrokeColor(red: 154 / 255, green: 163 / 255, blue: 177 / 255, alpha: 1); t.strokePath()
        t.saveGState()
        t.translateBy(x: -e * 4e-3, y: 0)
        stem(); t.setLineWidth(e * 4e-3); t.setStrokeColor(red: 1, green: 1, blue: 1, alpha: 0.75); t.strokePath()
        t.restoreGState()

        var T = RGB8(look.ball.0, look.ball.1, look.ball.2)
        var L = look.pulse(a?.face.time ?? 0.3)
        if let a, a.switched < 0.3 {
            let y = RobotLight.of(a.previous), g = a.switched / 0.3
            T = RGB8(y.ball.0, y.ball.1, y.ball.2).mix(T, g)
            L = y.pulse(a.face.time + 10) * (1 - g) + L * g
        }
        if let a, a.age < 0.55 { L *= RobotLighting.smooth(0.1, 0.5, a.age) }

        let C = ball * e * o.sx, S = P.x, Y = P.y
        let D = RGB8(168, 174, 186).mix(T.mix(.white, 0.35), L), W = RGB8(150, 158, 172).mix(T, 0.5)
        let U = D.mix(W, 0.48), G = RGB8(70, 76, 88).mix(T.mix(RGB8(90, 96, 108), 0.5), L * 0.55)
        func stop(_ l: Double, _ c: RGB8, _ a: Double = 1) -> (Double, Double, Double, Double, Double) {
            (l, c.r.rounded(), c.g.rounded(), c.b.rounded(), a)
        }
        let circle = { (x: Double, y: Double, r: Double) in CGRect(x: x - r, y: y - r, width: 2 * r, height: 2 * r) }
        if L > 0.01 {
            t.saveGState()
            t.setBlendMode(.plusLighter)
            t.addEllipse(in: circle(S, Y, C * 4.2))
            t.clip()
            t.radial([stop(0, T, 0.5 * L), stop(0.35, T, 0.14 * L), stop(1, T, 0)], CGPoint(x: S, y: Y), C * 0.6, CGPoint(x: S, y: Y), C * 4.2)
            t.restoreGState()
        }
        t.saveGState()
        t.addEllipse(in: circle(S, Y + C * 0.9, C * 0.7))
        t.clip()
        t.radial([(0, 20, 24, 32, 0.28), (1, 20, 24, 32, 0)], CGPoint(x: S, y: Y + C * 0.9), 0, CGPoint(x: S, y: Y + C * 0.9), C * 0.7)
        t.restoreGState()

        t.saveGState()
        t.addEllipse(in: circle(S, Y, C))
        t.clip()
        t.radial([stop(0, D.mix(.white, 0.6 + L * 0.3)), stop(0.38, D), stop(0.78, U), stop(1, G)],
                 CGPoint(x: S - C * 0.18, y: Y - C * 0.22), C * 0.05, CGPoint(x: S, y: Y), C)
        t.radial([(0, 255, 255, 255, 0.95), (1, 255, 255, 255, 0)], CGPoint(x: S - C * 0.38, y: Y - C * 0.42), 0,
                 CGPoint(x: S - C * 0.38, y: Y - C * 0.42), C * 0.38)
        t.restoreGState()
        t.addEllipse(in: circle(S, Y, C))
        t.setLineWidth(max(0.75 / scale, C * 0.07))
        t.setStrokeColor(red: 28 / 255, green: 32 / 255, blue: 42 / 255, alpha: 0.28)
        t.strokePath()
    }
}
