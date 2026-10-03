import Foundation

/// Small always-on motion layered over every pose: gaze wander, blinks, float, breath.
struct BlobLife {
    var dYaw = 0.0, dPitch = 0.0, dRoll = 0.0   // degrees
    var lid = 1.0                              // eye openness multiplier
    var driftX = 0.0, driftY = 0.0             // units
    var breath = 1.0                           // scale multiplier

    static func at(_ t: Double, seed: Double, state: BlobState) -> BlobLife {
        func wave(_ period: Double, _ phase: Double) -> Double {
            sin(2 * .pi * t / period + phase + seed)
        }
        let w = state.wander
        return BlobLife(
            dYaw: (wave(10.7, 0.3) * 6 + wave(3.9, 1.7) * 2) * w,
            dPitch: (wave(8.3, 2.2) * 4 + wave(4.6, 0.9) * 1.2) * w,
            dRoll: wave(12.9, 4.1) * 2.5 * w,
            lid: lid(t + seed * 7),
            driftX: wave(7.3, 1.1) * 0.012,
            driftY: wave(5.9, 0.4) * 0.014,
            breath: 1 + sin(2 * .pi * t / state.breathPeriod) * state.breathDepth)
    }

    // MARK: Blinks

    private static let blinkLength = 0.18
    private static let schedulePeriod = 600.0

    /// Irregular blink times: 2.2-5.2 s apart, sometimes a quick double blink.
    private static let blinks: [Double] = {
        // SplitMix64, seeded, so the rhythm is stable between launches
        var s: UInt64 = 0xA07B
        func rand() -> Double {
            s &+= 0x9E37_79B9_7F4A_7C15
            var z = s
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return Double((z ^ (z >> 31)) >> 11) / Double(1 << 53)
        }
        var times: [Double] = []
        var t = 1.1
        while t < schedulePeriod {
            times.append(t)
            if rand() < 0.15 { t += 0.26; times.append(t) }
            t += 2.2 + rand() * 3.0
        }
        return times
    }()

    /// 1 = open. Fast close (40%), slower open (60%).
    private static func lid(_ time: Double) -> Double {
        let t = time.truncatingRemainder(dividingBy: schedulePeriod)
        for b in blinks {
            if t < b { break }
            let r = (t - b) / blinkLength
            if r <= 1 { return r < 0.4 ? 1 - r / 0.4 : (r - 0.4) / 0.6 }
        }
        return 1
    }
}
