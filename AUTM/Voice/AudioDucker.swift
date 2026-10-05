import AudioToolbox
import CoreAudio
import Foundation
import os

/// Dims other audio while Autm listens: eases the Mac's output volume down to a fraction of where
/// it was, then back. Restoring is synchronous when it matters (before a voice request is sent),
/// so "turn the volume up" starts from your real level, not the dimmed one. If you move the
/// volume yourself while it's dimmed, your change wins and nothing is restored. The original level
/// is saved, so a crash mid-duck is undone at the next launch.
final class AudioDucker {
    /// Fraction of the current volume to dim to.
    var level: Float = 0.3

    private let log = Logger(subsystem: "autm", category: "voice")
    private var device: AudioObjectID?
    private var original: Float = 0
    private var lastSet: Float = 0
    private var ramp: Task<Void, Never>?
    private static let savedKey = "AUTMDuckedVolume"

    private var ducked: Bool { device != nil }

    init() {
        recoverFromCrash()
    }

    /// Ease the volume down (~200 ms). No-op if already dimmed, muted, very quiet, or the
    /// output device has no adjustable volume (some HDMI/USB outputs).
    func duck() {
        guard !ducked, let id = Self.defaultOutput(), Self.canSetVolume(id), !Self.isMuted(id),
              let volume = Self.volume(id), volume > 0.04 else { return }
        device = id
        original = volume
        lastSet = volume
        UserDefaults.standard.set(volume, forKey: Self.savedKey)
        let target = volume * level
        rampTo(target, on: id, steps: 8, over: .milliseconds(200))
        log.info("ducked audio \(volume, format: .fixed(precision: 2)) -> \(target, format: .fixed(precision: 2))")
    }

    /// Ease back up (~120 ms). Call `restoreNow()` before anything reads the volume.
    func restore() {
        guard let id = device, userHasNotChanged(id) else { return finish() }
        rampTo(original, on: id, steps: 5, over: .milliseconds(120), then: { [weak self] in self?.finish() })
    }

    /// Put the volume back immediately (synchronous). Safe to call any time.
    func restoreNow() {
        ramp?.cancel()
        ramp = nil
        if let id = device, userHasNotChanged(id) {
            Self.setVolume(original, on: id)
        }
        finish()
    }

    #if DEBUG
    /// -AUTMDuckTest: dim, hold, change nothing, restore; logs each level.
    func selfTest() async {
        let before = Self.defaultOutput().flatMap(Self.volume) ?? -1
        duck()
        try? await Task.sleep(for: .milliseconds(600))
        let during = Self.defaultOutput().flatMap(Self.volume) ?? -1
        restore()
        try? await Task.sleep(for: .milliseconds(400))
        let after = Self.defaultOutput().flatMap(Self.volume) ?? -1
        log.info("duck test: before \(before, format: .fixed(precision: 3)) during \(during, format: .fixed(precision: 3)) after \(after, format: .fixed(precision: 3))")
    }
    #endif

    // MARK: internals

    private func finish() {
        device = nil
        UserDefaults.standard.removeObject(forKey: Self.savedKey)
    }

    /// True unless the volume moved away from what we last set (you changed it while dimmed).
    private func userHasNotChanged(_ id: AudioObjectID) -> Bool {
        guard let now = Self.volume(id) else { return false }
        let ours = abs(now - lastSet) < 0.03
        if !ours { log.info("volume changed while dimmed; leaving it") }
        return ours
    }

    private func rampTo(_ target: Float, on id: AudioObjectID, steps: Int, over duration: Duration,
                        then done: (() -> Void)? = nil) {
        ramp?.cancel()
        let start = lastSet
        ramp = Task { @MainActor [weak self] in
            for i in 1...steps {
                guard !Task.isCancelled, let self else { return }
                let t = Float(i) / Float(steps)
                let eased = 1 - (1 - t) * (1 - t)                 // ease-out
                let v = start + (target - start) * eased
                Self.setVolume(v, on: id)
                self.lastSet = v
                if i < steps { try? await Task.sleep(for: duration / steps) }
            }
            done?()
        }
    }

    private func recoverFromCrash() {
        guard UserDefaults.standard.object(forKey: Self.savedKey) != nil else { return }
        let saved = UserDefaults.standard.float(forKey: Self.savedKey)
        if let id = Self.defaultOutput(), Self.canSetVolume(id) {
            Self.setVolume(saved, on: id)
            log.info("restored volume \(saved, format: .fixed(precision: 2)) left dimmed by a previous run")
        }
        UserDefaults.standard.removeObject(forKey: Self.savedKey)
    }

    // MARK: Core Audio

    private static func address(_ selector: AudioObjectPropertySelector,
                                scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    private static func defaultOutput() -> AudioObjectID? {
        var id = AudioObjectID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioObjectID>.size)
        var addr = address(kAudioHardwarePropertyDefaultOutputDevice)
        let status = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return status == noErr && id != kAudioObjectUnknown ? id : nil
    }

    private static var volumeAddress: AudioObjectPropertyAddress {
        address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume, scope: kAudioDevicePropertyScopeOutput)
    }

    private static func canSetVolume(_ id: AudioObjectID) -> Bool {
        var addr = volumeAddress
        var settable: DarwinBoolean = false
        return AudioObjectHasProperty(id, &addr)
            && AudioObjectIsPropertySettable(id, &addr, &settable) == noErr && settable.boolValue
    }

    private static func volume(_ id: AudioObjectID) -> Float? {
        var addr = volumeAddress
        var value: Float32 = 0
        var size = UInt32(MemoryLayout<Float32>.size)
        return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr ? value : nil
    }

    private static func setVolume(_ value: Float, on id: AudioObjectID) {
        var addr = volumeAddress
        var v = Float32(max(0, min(1, value)))
        AudioObjectSetPropertyData(id, &addr, 0, nil, UInt32(MemoryLayout<Float32>.size), &v)
    }

    private static func isMuted(_ id: AudioObjectID) -> Bool {
        var addr = address(kAudioDevicePropertyMute, scope: kAudioDevicePropertyScopeOutput)
        guard AudioObjectHasProperty(id, &addr) else { return false }
        var muted: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &muted) == noErr && muted != 0
    }
}
