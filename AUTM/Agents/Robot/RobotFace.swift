import Foundation

/// The LED matrix: 22 × 14 for the face, grown to cover the whole glass.
struct LEDGrid {
    static let faceCols = 22, faceRows = 14

    var v: [Double]
    let cols, rows, ox, oy: Int

    init(cols c: Int, rows r: Int) {
        cols = Self.faceCols + 2 * max(0, Int((Double(c - Self.faceCols) / 2).rounded(.up)))
        rows = Self.faceRows + 2 * max(0, Int((Double(r - Self.faceRows) / 2).rounded(.up)))
        ox = (cols - Self.faceCols) / 2
        oy = (rows - Self.faceRows) / 2
        v = [Double](repeating: 0, count: cols * rows)
    }

    mutating func clear() { for i in v.indices { v[i] = 0 } }

    /// Light one LED (face coordinates), keeping the brighter value.
    mutating func set(_ x: Int, _ y: Int, _ value: Double) {
        let o = x + ox, i = y + oy
        guard o >= 0, i >= 0, o < cols, i < rows else { return }
        let k = i * cols + o
        if value > v[k] { v[k] = value }
    }

    mutating func rect(_ x: Int, _ y: Int, _ w: Int, _ h: Int, _ value: Double) {
        guard w > 0, h > 0 else { return }
        for a in y..<(y + h) { for r in x..<(x + w) { set(r, a, value) } }
    }

    /// `#` lit, `+` half lit.
    mutating func pattern(_ x: Int, _ y: Int, _ rows: [[UInt8]], _ value: Double) {
        for (a, row) in rows.enumerated() {
            for (r, ch) in row.enumerated() {
                if ch == 35 { set(x + r, y + a, value) } else if ch == 43 { set(x + r, y + a, value * 0.5) }
            }
        }
    }
}

/// The faces drawn on the matrix, one per mood.
enum RobotFaces {
    private static let leftEye = 6, rightEye = 13, eyeTop = 5
    private static func rows(_ s: [String]) -> [[UInt8]] { s.map { Array($0.utf8) } }
    private static let happyEye = rows(["..#..", ".#.#.", "#...#"])
    private static let crossEye = rows(["#...#", ".#.#.", "..#..", ".#.#.", "#...#"])
    private static let bigZ = rows(["####", "..#.", ".#..", "####"])
    private static let smallZ = rows(["###", ".#.", "###"])
    private static let smile = rows(["#......#", ".######."])
    private static let winkSmile = rows(["#....#", ".####."])

    /// A voice-like wobble, 0...1.
    static func wobble(_ n: Double) -> Double {
        0.5 + 0.25 * sin(n * 1.7) + 0.15 * sin(n * 3.1 + 1.3) + 0.1 * sin(n * 5.3 + 4.1)
    }

    /// Block eyes `height` LEDs tall; `lid` dims their top row (heavy-lidded).
    private static func eyes(_ g: inout LEDGrid, _ f: RobotFaceInput, height s: Int = 4, brightness e: Double = 1,
                             dy o: Int = 0, lid i: Double = 0, only: Int? = nil) {
        let a = Int(jsRound(f.lookX)), r = Int(jsRound(f.lookY)) + o
        let l = max(1, Int(jsRound(Double(s) - Double(s - 1) * f.blink)))
        let h = eyeTop + Int((Double(4 - s) / 2).rounded(.down)) + r + Int((Double(s - l) / 2).rounded(.down))
        for c in [leftEye, rightEye] where only == nil || only == c {
            if i > 0 && l > 1 {
                g.rect(c + a, h, 3, 1, e * (1 - i))
                g.rect(c + a, h + 1, 3, l - 1, e)
            } else {
                g.rect(c + a, h, 3, l, e)
            }
        }
    }

    static func draw(_ mood: RobotMood, _ g: inout LEDGrid, _ f: RobotFaceInput) {
        switch mood {
        case .idle:
            eyes(&g, f)
        case .thinking:
            var t = f
            t.lookX += f.side * 1.4
            t.lookY -= 1.2
            eyes(&g, t, height: 3, lid: 0.45)
            for s in 0..<3 {
                let e = (f.time * 1.6 - Double(s) * 0.22).truncatingRemainder(dividingBy: 1)
                let o = e < 0.35 ? sin(e / 0.35 * .pi) : 0
                g.rect(6 + s * 4, 11 - (o > 0.5 ? 1 : 0), 2, 2, 0.28 + 0.72 * o)
            }
        case .searching:
            eyes(&g, f)
            let lo = Double(-g.ox), hi = Double(LEDGrid.faceCols - 1 + g.ox)
            let o = lo + (sin(f.time * 1.6 + 0.4) * 0.5 + 0.5) * (hi - lo)
            let dir = cos(f.time * 1.6 + 0.4) > 0 ? -1.0 : 1.0
            for a in 0..<5 {
                let x = Int(jsRound(o + dir * Double(a))), l = 0.32 * (1 - Double(a) / 5)
                for y in -g.oy..<(LEDGrid.faceRows + g.oy) { g.set(x, y, l) }
            }
        case .listening:
            eyes(&g, f, dy: -1)
            // a live equaliser; it follows the mic when there's a level
            let gain = f.level > 0.01 ? 0.35 + 1.1 * f.level : 1
            for s in 0..<12 {
                let e = 1 - abs(Double(s) - 5.5) / 7
                let o = wobble(f.time * 7 + Double(s) * 1.9 + f.seed * 10) * e * gain
                let n = max(1, min(4, Int(jsRound(o * 4))))
                for a in 0..<n { g.set(5 + s, 12 - a, 0.75 - Double(a) * 0.12) }
            }
        case .speaking:
            eyes(&g, f, dy: -1)
            let env = f.level > 0.01 ? f.level : max(0, sin(f.time * 2.1) * 0.5 + sin(f.time * 3.7 + 1) * 0.5)
            for e in 0..<8 {
                let o = 1 - abs(Double(e) - 3.5) / 5
                let i = wobble(f.time * 11 + Double(e) * 0.9) * o * (0.35 + env)
                let a = i > 0.55 ? 3 : i > 0.28 ? 2 : 1
                g.rect(7 + e, a == 3 ? 10 : 11, 1, a, 1)
            }
        case .working:
            var t = f
            t.lookY += 1
            eyes(&g, t, height: 2)
            let s = (f.time / 2.6).truncatingRemainder(dividingBy: 1), done = Int(jsRound(s * 12))
            for o in 0..<12 { g.set(5 + o, 11, o < done ? 0.95 : 0.16) }
            g.set(4, 11, 0.4)
            g.set(17, 11, 0.4)
        case .happy:
            let s = Int(jsRound(max(0, sin(f.time * 5.6)) * -1))
            g.pattern(leftEye - 1, eyeTop + s, happyEye, 1)
            g.pattern(rightEye - 1, eyeTop + s, happyEye, 1)
            g.pattern(7, 10 + s, smile, 0.9)
        case .error:
            let s = sin(f.time * 7) > -0.6 ? 1.0 : 0.55
            g.pattern(leftEye - 1, 4, crossEye, s)
            g.pattern(rightEye - 1, 4, crossEye, s)
            for e in 0..<8 { g.set(7 + e, e % 2 == 1 ? 11 : 12, 0.8) }
        case .sleeping:
            for s in [leftEye, rightEye] {
                g.set(s - 1, 7, 0.32)
                g.rect(s, 8, 3, 1, 0.42)
                g.set(s + 3, 7, 0.32)
            }
            for (offset, big) in [(0.0, true), (1.1, false)] {
                let o = ((f.time + offset) / 2.2).truncatingRemainder(dividingBy: 1)
                g.pattern(16 + Int(jsRound(o * 2)), Int(jsRound(5 - o * 5)), big ? bigZ : smallZ, sin(o * .pi) * 0.6)
            }
        case .wink:
            // one eye open, the other squeezed shut, and a grin
            eyes(&g, f, only: leftEye)
            let a = Int(jsRound(f.lookX)), r = Int(jsRound(f.lookY))
            g.rect(rightEye + a, eyeTop + 2 + r, 3, 1, 1)
            g.set(rightEye + a - 1, eyeTop + 1 + r, 0.6)
            g.set(rightEye + a + 3, eyeTop + 1 + r, 0.6)
            g.pattern(8, 10, winkSmile, 0.9)
        }
    }
}

/// Each mood's antenna light: its color, how it pulses, and a screen tint when it overrides the LEDs.
struct RobotLight {
    let screen: (Double, Double, Double)?
    let ball: (Double, Double, Double)
    let pulse: (Double) -> Double

    static func of(_ mood: RobotMood) -> RobotLight {
        let warm = (255.0, 250.0, 240.0)
        switch mood {
        case .idle, .wink: return RobotLight(screen: nil, ball: warm) { 0.75 + 0.1 * sin($0 * 1.4) }
        case .thinking: return RobotLight(screen: nil, ball: (255, 184, 64)) { 0.45 + 0.55 * (0.5 + 0.5 * sin($0 * 4.2)) }
        case .searching:
            return RobotLight(screen: nil, ball: (90, 220, 255)) { ($0 * 2.4).truncatingRemainder(dividingBy: 1) < 0.18 ? 1 : 0.25 }
        case .listening: return RobotLight(screen: nil, ball: (96, 255, 150)) { _ in 0.95 }
        case .speaking: return RobotLight(screen: nil, ball: warm) { 0.55 + 0.45 * RobotFaces.wobble($0 * 11) }
        case .working:
            return RobotLight(screen: nil, ball: (110, 160, 255)) { ($0 * 1.7).truncatingRemainder(dividingBy: 1) < 0.5 ? 1 : 0.35 }
        case .happy: return RobotLight(screen: nil, ball: (255, 130, 200)) { 0.8 + 0.2 * sin($0 * 8) }
        case .error:
            return RobotLight(screen: (255, 70, 64), ball: (255, 60, 50)) { ($0 * 3).truncatingRemainder(dividingBy: 1) < 0.5 ? 1 : 0.15 }
        case .sleeping: return RobotLight(screen: nil, ball: warm) { _ in 0 }
        }
    }
}
