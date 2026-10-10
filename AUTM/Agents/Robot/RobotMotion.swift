import CoreGraphics
import Foundation

/// What the robot is doing: its own face on the screen, its own motion and its own antenna light.
enum RobotMood: String, CaseIterable {
    case idle, thinking, searching, listening, speaking, working, happy, error, sleeping, wink

    init(_ blob: BlobState) {
        switch blob {
        case .idle: self = .idle
        case .listening: self = .listening
        case .speaking: self = .speaking
        case .thinking: self = .thinking
        case .wink: self = .wink
        case .happy, .done: self = .happy
        case .alert: self = .error
        case .sleep: self = .sleeping
        }
    }

    /// The head follows a nearby pointer in these.
    var followsPointer: Bool { [.idle, .listening, .happy, .speaking, .wink].contains(self) }
}

/// One frame of the head's pose: radians, and model units for the offsets.
struct RobotPose {
    var yaw = 0.0, pitch = 0.0, roll = 0.0
    var x = 0.0, lift = 0.0
    var sx = 1.0, sy = 1.0                 // squash and stretch
    var antennaX = 0.0, antennaZ = 0.0

    /// The still pose of a state (paused, reduced motion, snapshots).
    static func still(_ mood: RobotMood) -> RobotPose {
        switch mood {
        case .thinking: RobotPose(yaw: 0.24, pitch: 0.17, roll: -0.13)
        case .searching: RobotPose(yaw: 0.3, roll: -0.04)
        case .listening: RobotPose(yaw: -0.14, pitch: 0.02, roll: 0.17)
        case .working: RobotPose(pitch: -0.16)
        case .happy: RobotPose(pitch: 0.08, roll: 0.06)
        case .error: RobotPose(pitch: -0.06, roll: -0.05)
        case .sleeping: RobotPose(yaw: 0.06, pitch: -0.34, roll: 0.13)
        case .idle, .speaking, .wink: RobotPose(yaw: -0.18, pitch: 0.04, roll: 0.03)
        }
    }
}

/// What the face on the screen needs.
struct RobotFaceInput {
    var lookX = 0.0, lookY = 0.0           // in LEDs
    var blink = 0.0                        // 0 open ... 1 shut
    var time = 0.0                         // seconds in this state
    var side = 1.0                         // which way it's thinking
    var seed = 0.0
    var level = 0.0                        // voice level 0...1 (listening, speaking)
}

/// A damped spring.
private struct Spring {
    var x = 0.0, v = 0.0
    mutating func step(_ target: Double, _ dt: Double, _ freq: Double, _ damping: Double) {
        let w = freq * 2 * .pi
        v += (w * w * (target - x) - 2 * damping * w * v) * dt
        x += v * dt
    }
}

/// Seeded and stable, so a row of heads doesn't move in unison.
struct RobotRandom {
    private var t: UInt32
    init(seed: Double) {
        let s = UInt32(truncatingIfNeeded: Int64((seed * 4_294_967_295).rounded(.down)))
        t = s == 0 ? 1 : s
    }
    mutating func next() -> Double {
        t = t &+ 1_831_565_813
        var s = t
        s = (s ^ (s >> 15)) &* (s | 1)
        s ^= s &+ ((s ^ (s >> 7)) &* (s | 61))
        return Double(s ^ (s >> 14)) / 4_294_967_296
    }
}

@inline(__always) func clamp(_ x: Double, _ lo: Double, _ hi: Double) -> Double { min(hi, max(lo, x)) }
/// JavaScript's Math.round: halves go up.
@inline(__always) func jsRound(_ x: Double) -> Double { (x + 0.5).rounded(.down) }

/// The head's life: glances, blinks, hops, nods and the antenna's whip, stepped at 120 Hz.
final class RobotMotion {
    private(set) var pose = RobotPose()
    private(set) var face: RobotFaceInput
    private(set) var state: RobotMood
    private(set) var shown: RobotMood          // the face on screen (a click shows happy for a moment)
    private(set) var previous: RobotMood       // the face it's cross-fading from
    private(set) var switched = 10.0           // seconds since the face changed
    private(set) var age = 0.0                 // seconds since it powered on
    private(set) var time = 0.0
    private var since = 0.0

    /// Points from the head's centre (x right, y down), or nil when there's no pointer nearby.
    var pointer: CGPoint?
    var level = 0.0

    private var yaw = Spring(), pitch = Spring(), roll = Spring(), sway = Spring(), squash = Spring()
    private var antX = Spring(), antZ = Spring()
    private var lastV = (roll: 0.0, pitch: 0.0, sway: 0.0)
    private struct Jump { var age = 0.0; let height, spin, lean, air: Double; var landed = false }
    private var jump: Jump?
    private var look = (yaw: 0.0, pitch: 0.0, x: 0.0, y: 0.0)
    private var nextLook = 0.6, nextBlink = 1.5, blinkAge = -1.0, nextHop = 8.0, nextSide = 4.0
    private var reactUntil = -1.0, nextNod = 2.5
    private var random: RobotRandom

    init(seed: Double, state: RobotMood) {
        random = RobotRandom(seed: seed)
        self.state = state
        shown = state
        previous = state
        face = RobotFaceInput(seed: seed)
        nextBlink = 1 + random.next() * 3
        nextHop = 6 + random.next() * 6
    }

    func setState(_ s: RobotMood) {
        guard s != state else { return }
        state = s
        since = 0
        nextLook = 0
        nextHop = time + (s == .happy ? 0.2 : 3 + random.next() * 4)
        if s == .happy { hop(0.22, 1) }
    }

    /// A click: a hop with a full turn and a happy face.
    func poke() {
        hop(0.24, random.next() < 0.5 ? 1 : -1)
        reactUntil = time + 1.6
    }

    private func hop(_ height: Double, _ spin: Double) {
        guard jump == nil else { return }
        jump = Jump(height: height, spin: spin, lean: (random.next() - 0.5) * 0.3, air: 0.42 + height * 0.45)
    }

    func update(_ dt: Double) {
        guard dt > 0 else { return }
        let n = max(1, Int((dt / (1.0 / 120)).rounded(.up)))
        for _ in 0..<n { step(dt / Double(n)) }
    }

    private static let crouch = 0.11

    private func step(_ dt: Double) {
        time += dt; since += dt; age += dt; switched += dt
        let s = time
        let showing: RobotMood = s < reactUntil ? .happy : state
        if showing != shown { previous = shown; shown = showing; switched = 0 }

        var ty = 0.0, tp = 0.0, tr = 0.0, lift = sin(s * 1.9) * 8e-3
        var lookX = 0.0, lookY = 0.0, freq = 1.3, damp = 0.62, shake = 0.0
        if s > nextLook {
            look.yaw = (random.next() - 0.5) * 0.75
            look.pitch = (random.next() - 0.5) * 0.24
            look.x = clamp(jsRound(look.yaw * 5), -2, 2)
            look.y = random.next() < 0.3 ? -1 : random.next() < 0.2 ? 1 : 0
            nextLook = s + 1.4 + random.next() * 2.6
        }
        switch state {
        case .idle, .wink:
            ty = look.yaw; tp = look.pitch; tr = -look.yaw * 0.16; lookX = look.x; lookY = look.y
            if s > nextHop {
                hop(0.15 + random.next() * 0.07, random.next() < 0.35 ? (random.next() < 0.5 ? 1 : -1) : 0)
                nextHop = s + 7 + random.next() * 7
            }
        case .thinking:
            if s > nextSide { face.side = -face.side; nextSide = s + 3 + random.next() * 2 }
            let side = face.side
            ty = 0.24 * side + sin(s * 0.9) * 0.05; tp = 0.17 + sin(s * 1.3) * 0.03; tr = -0.13 * side; freq = 0.9
        case .searching:
            let a = s * 1.6
            ty = sin(a) * 0.55; tp = -0.04 + sin(a * 2) * 0.04; tr = sin(a) * -0.06
            lookX = clamp(sin(a + 0.4) * 3, -3, 3); freq = 2.2; damp = 0.8
        case .listening:
            ty = -0.14; tp = 0.02; tr = 0.17
            if s > nextNod { pitch.v -= 0.9; nextNod = s + 2 + random.next() * 2.5 }
        case .speaking:
            ty = sin(s * 0.7) * 0.12
            tp = 0.03 + sin(s * 6.3) * 0.025 * (0.5 + 0.5 * sin(s * 2.1))
            tr = sin(s * 0.9) * 0.05
            lift += abs(sin(s * 6.3)) * 0.01; freq = 1.8
        case .working:
            ty = sin(s * 0.8) * 0.08; tp = -0.16; tr = sin(s * 0.5) * 0.04
            lift += abs(sin(s * 7)) * 0.012
            if s > nextHop { hop(0.2, random.next() < 0.5 ? 1 : -1); nextHop = s + 5 + random.next() * 3 }
        case .happy:
            ty = sin(s * 2.2) * 0.18; tr = sin(s * 4.4) * 0.12; tp = 0.08
            if s > nextHop {
                hop(0.17, random.next() < 0.34 ? (random.next() < 0.5 ? 1 : -1) : 0)
                nextHop = s + 1.05 + random.next() * 0.4
            }
        case .error:
            let k = s.truncatingRemainder(dividingBy: 2.4) / 0.7
            shake = k < 1 ? sin(k * .pi * 7) * 0.22 * (1 - k) : 0
            tp = -0.06; tr = -0.05; freq = 1.6
        case .sleeping:
            tp = -0.34; tr = 0.13; ty = 0.06; lift = sin(s * 1.15) * 0.016; freq = 0.55; damp = 0.9
            if s > nextNod { pitch.v -= 0.5; nextNod = s + 5 + random.next() * 4 }
        }
        if let p = pointer, state.followsPointer {
            ty = clamp(p.x / 260, -1, 1) * 0.55
            tp = -clamp(p.y / 260, -1, 1) * 0.32
            tr = -ty * 0.12 + (state == .listening ? 0.12 : 0)
            lookX = clamp(p.x / 120, -2.4, 2.4)
            lookY = clamp(p.y / 160, -1.4, 1.4)
        }
        yaw.step(ty, dt, freq, damp); pitch.step(tp, dt, freq, damp); roll.step(tr, dt, freq, damp)
        sway.step(0, dt, 1.2, 0.7)

        var hopLift = 0.0, spin = 0.0, lean = 0.0, crouch = 0.0
        if var j = jump {
            j.age += dt
            if j.age < Self.crouch {
                crouch = 0.14
            } else {
                let k = (j.age - Self.crouch) / j.air
                if k < 1 {
                    if k < 0.06 && squash.x > 0.05 { squash.v = -2.6; antZ.v -= 3 }
                    hopLift = 4 * j.height * k * (1 - k)
                    spin = j.spin * .pi * 2 * Self.easeInOutCubic(clamp(k * 1.08, 0, 1))
                    lean = j.lean * sin(k * .pi)
                    crouch = k < 0.5 ? -0.05 : 0
                } else if j.landed {
                    if j.age - Self.crouch - j.air > 0.35 { jump = nil }
                } else {
                    j.landed = true
                    squash.v += 3.2
                    antX.v += (random.next() < 0.5 ? -1 : 1) * (2.5 + random.next() * 2)
                    antZ.v += 3.5
                }
            }
            if jump != nil { jump = j }
        }
        squash.step(crouch, dt, 3.2, 0.32)

        if s > nextBlink {
            blinkAge = 0
            nextBlink = s + 2.2 + random.next() * 3.5
            if random.next() < 0.2 { nextBlink = s + 0.35 }
        }
        var blink = 0.0
        if blinkAge >= 0 {
            blinkAge += dt
            blink = sin(clamp(blinkAge / 0.17, 0, 1) * .pi)
            if blinkAge > 0.17 { blinkAge = -1 }
        }

        let aRoll = (roll.v - lastV.roll) / dt, aPitch = (pitch.v - lastV.pitch) / dt, aSway = (sway.v - lastV.sway) / dt
        lastV = (roll.v, pitch.v, sway.v)
        antX.v -= (aRoll * 0.05 + aSway * 0.3) * dt * 6
        antZ.v -= aPitch * 0.05 * dt * 6
        antX.step(0, dt, 2.3, 0.09); antZ.step(0, dt, 2.3, 0.09)
        antX.x = clamp(antX.x, -0.7, 0.7); antZ.x = clamp(antZ.x, -0.7, 0.7)

        let c = squash.x
        pose = RobotPose(yaw: yaw.x + spin + shake, pitch: pitch.x, roll: roll.x + lean, x: sway.x, lift: hopLift + lift,
                         sx: 1 + c * 0.55, sy: 1 - c, antennaX: antX.x, antennaZ: antZ.x)
        face.lookX = lookX
        face.lookY = lookY
        face.blink = state == .sleeping ? 0 : blink
        face.time = since
        face.level = level
    }

    private static func easeInOutCubic(_ n: Double) -> Double {
        n < 0.5 ? 4 * n * n * n : 1 - pow(-2 * n + 2, 3) / 2
    }
}
