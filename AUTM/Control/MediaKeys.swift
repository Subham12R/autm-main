import AppKit
import CoreAudio
import AudioToolbox

/// Volume and brightness keys, shown in the notch instead of the macOS HUD (Settings › Widgets ›
/// "Volume & brightness in the notch"). An event tap takes the key, applies the change itself
/// (CoreAudio for volume, DisplayServices for the built-in display's brightness) and drops the
/// event, so macOS never draws its own HUD. Anything it can't handle (an output without volume
/// control, an external display) passes through to macOS untouched.
final class MediaKeys {
    static let enabledKey = "hud.inNotch"
    static var enabled: Bool { UserDefaults.standard.object(forKey: enabledKey) as? Bool ?? true }

    private let state: NotchState
    private var tap: CFMachPort?
    private var hide: Task<Void, Never>?

    /// The bar in the notch talks to this one.
    private(set) static weak var current: MediaKeys?

    init(state: NotchState) {
        self.state = state
        Self.current = self
    }

    // MARK: From Autm ("turn the volume down", "brightness 40%")

    /// `value`: "40" (percent), "+12" / "-12" (by percent), "mute" / "unmute". Applies it with
    /// Autm's own control and shows the bar; ok = false when this output / display isn't one Autm
    /// controls (the backend then does it the macOS way).
    func command(_ kind: NotchState.LevelHUD.Kind, _ value: String) -> (ok: Bool, summary: String) {
        let v = value.trimmingCharacters(in: .whitespaces).lowercased()
        switch kind {
        case .volume:
            guard SystemVolume.available else { return (false, "This output's volume is controlled by macOS") }
            if v == "mute" || v == "unmute" {
                SystemVolume.muted = v == "mute"
                show(.init(kind: .volume, value: Double(SystemVolume.level ?? 0), muted: SystemVolume.muted,
                           micMuted: SystemVolume.micMuted))
                return (true, v == "mute" ? "Muted" : "Unmuted")
            }
            guard let target = Self.target(v, current: Double(SystemVolume.level ?? 0.5)) else { return (false, "How loud?") }
            set(.volume, to: target)
            return (true, "Volume \(Int((target * 100).rounded()))%")
        case .brightness:
            guard Brightness.available else { return (false, "This display's brightness is controlled by macOS") }
            guard let target = Self.target(v, current: Double(Brightness.level ?? 0.5)) else { return (false, "How bright?") }
            set(.brightness, to: target)
            return (true, "Brightness \(Int((target * 100).rounded()))%")
        }
    }

    private static func target(_ v: String, current: Double) -> Double? {
        let digits = v.trimmingCharacters(in: CharacterSet(charactersIn: "+-% "))
        guard let n = Double(digits) else { return nil }
        if v.hasPrefix("+") { return min(1, current + n / 100) }
        if v.hasPrefix("-") { return max(0, current - n / 100) }
        return max(0, min(1, n / 100))
    }

    // MARK: From the bar (drag, buttons)

    func set(_ kind: NotchState.LevelHUD.Kind, to value: Double) {
        let v = Float(max(0, min(1, value)))
        switch kind {
        case .volume:
            SystemVolume.level = v
            SystemVolume.muted = v == 0
            show(.init(kind: .volume, value: Double(v), muted: v == 0, micMuted: SystemVolume.micMuted))
        case .brightness:
            Brightness.level = v
            show(.init(kind: .brightness, value: Double(v)))
        }
    }

    func toggleMute() {
        SystemVolume.muted.toggle()
        show(.init(kind: .volume, value: Double(SystemVolume.level ?? 0), muted: SystemVolume.muted,
                   micMuted: SystemVolume.micMuted))
    }

    func toggleMic() {
        guard let m = SystemVolume.micMuted else { return }
        SystemVolume.micMuted = !m
        FileLog.write("mediakeys", "microphone \(m ? "on" : "muted")")
        if var l = state.level { l.micMuted = SystemVolume.micMuted; show(l) }
    }

    /// Needs Accessibility; call again when it's granted.
    func start() {
        guard tap == nil, AXIsProcessTrusted() else { return }
        let me = Unmanaged.passUnretained(self).toOpaque()
        guard let tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
                                          eventsOfInterest: CGEventMask(1 << 14),        // NX_SYSDEFINED
                                          callback: { _, type, event, ctx in
                                              guard let ctx else { return Unmanaged.passUnretained(event) }
                                              let keys = Unmanaged<MediaKeys>.fromOpaque(ctx).takeUnretainedValue()
                                              return MainActor.assumeIsolated { keys.handle(type, event) }
                                          }, userInfo: me) else {
            FileLog.write("mediakeys", "couldn't watch the media keys")
            return
        }
        self.tap = tap
        let source = CFMachPortCreateRunLoopSource(nil, tap, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
        CGEvent.tapEnable(tap: tap, enable: true)
        FileLog.write("mediakeys", "watching volume and brightness keys")
    }

    private func handle(_ type: CGEventType, _ event: CGEvent) -> Unmanaged<CGEvent>? {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
            return Unmanaged.passUnretained(event)
        }
        guard Self.enabled, type.rawValue == 14, let ns = NSEvent(cgEvent: event), ns.subtype.rawValue == 8 else {
            return Unmanaged.passUnretained(event)
        }
        let key = Int((ns.data1 & 0xFFFF_0000) >> 16)
        let down = ((ns.data1 & 0xFF00) >> 8) == 0xA
        let fine = ns.modifierFlags.contains([.option, .shift])          // quarter steps, like macOS
        let handled: Bool
        switch key {
        case 0, 1, 7:                                                     // sound up, down, mute
            handled = SystemVolume.available
            if handled && down { volume(key, fine: fine) }
        case 2, 3:                                                        // brightness up, down
            handled = Brightness.available
            if handled && down { brightness(up: key == 2, fine: fine) }
        default:
            handled = false
        }
        return handled ? nil : Unmanaged.passUnretained(event)
    }

    private func volume(_ key: Int, fine: Bool) {
        let step: Float = fine ? 1 / 64 : 1 / 16
        var muted = SystemVolume.muted
        var v = SystemVolume.level ?? 0
        if key == 7 {
            muted.toggle()
        } else {
            v = max(0, min(1, ((v / step).rounded() + (key == 0 ? 1 : -1)) * step))
            SystemVolume.level = v
            muted = v == 0
        }
        SystemVolume.muted = muted
        show(.init(kind: .volume, value: Double(v), muted: muted, micMuted: SystemVolume.micMuted))
    }

    private func brightness(up: Bool, fine: Bool) {
        let step: Float = fine ? 1 / 64 : 1 / 16
        guard let b = Brightness.level else { return }
        let v = max(0, min(1, ((b / step).rounded() + (up ? 1 : -1)) * step))
        Brightness.level = v
        show(.init(kind: .brightness, value: Double(v)))
    }

    private func show(_ level: NotchState.LevelHUD) {
        state.level = level
        hide?.cancel()
        hide = Task { [weak self] in
            try? await Task.sleep(for: .seconds(1.5))
            // stays while the pointer is on it (dragging, a button), then 1.5 s after it leaves
            while let self, self.state.hovering, !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1.5))
            }
            guard !Task.isCancelled else { return }
            self?.state.level = nil
        }
    }
}

/// The default output's volume and mute, through CoreAudio.
enum SystemVolume {
    private static var device: AudioObjectID {
        var id = AudioObjectID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioObjectID>.size)
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return id
    }

    private static func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioDevicePropertyScopeOutput,
                                   mElement: kAudioObjectPropertyElementMain)
    }

    /// The output can change its volume (HDMI and some USB devices can't: macOS handles those).
    static var available: Bool {
        var addr = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume)
        var settable: DarwinBoolean = false
        let id = device
        return AudioObjectHasProperty(id, &addr) && AudioObjectIsPropertySettable(id, &addr, &settable) == noErr && settable.boolValue
    }

    static var level: Float? {
        get {
            var addr = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume)
            var v: Float32 = 0
            var size = UInt32(MemoryLayout<Float32>.size)
            return AudioObjectGetPropertyData(device, &addr, 0, nil, &size, &v) == noErr ? v : nil
        }
        set {
            guard var v = newValue else { return }
            var addr = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume)
            AudioObjectSetPropertyData(device, &addr, 0, nil, UInt32(MemoryLayout<Float32>.size), &v)
        }
    }

    /// The default input (microphone) muted; nil when it can't be muted.
    static var micMuted: Bool? {
        get {
            let id = inputDevice
            var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyMute, mScope: kAudioDevicePropertyScopeInput,
                                                  mElement: kAudioObjectPropertyElementMain)
            guard AudioObjectHasProperty(id, &addr) else { return nil }
            var v: UInt32 = 0
            var size = UInt32(MemoryLayout<UInt32>.size)
            return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &v) == noErr ? v != 0 : nil
        }
        set {
            guard let m = newValue else { return }
            var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyMute, mScope: kAudioDevicePropertyScopeInput,
                                                  mElement: kAudioObjectPropertyElementMain)
            var v: UInt32 = m ? 1 : 0
            AudioObjectSetPropertyData(inputDevice, &addr, 0, nil, UInt32(MemoryLayout<UInt32>.size), &v)
        }
    }

    private static var inputDevice: AudioObjectID {
        var id = AudioObjectID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioObjectID>.size)
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return id
    }

    static var muted: Bool {
        get {
            var addr = address(kAudioDevicePropertyMute)
            var v: UInt32 = 0
            var size = UInt32(MemoryLayout<UInt32>.size)
            return AudioObjectGetPropertyData(device, &addr, 0, nil, &size, &v) == noErr && v != 0
        }
        set {
            var addr = address(kAudioDevicePropertyMute)
            var v: UInt32 = newValue ? 1 : 0
            AudioObjectSetPropertyData(device, &addr, 0, nil, UInt32(MemoryLayout<UInt32>.size), &v)
        }
    }
}

/// The built-in display's brightness, through the system's DisplayServices (loaded at runtime;
/// if it isn't there, the brightness keys stay with macOS).
enum Brightness {
    private typealias GetFn = @convention(c) (CGDirectDisplayID, UnsafeMutablePointer<Float>) -> Int32
    private typealias SetFn = @convention(c) (CGDirectDisplayID, Float) -> Int32

    private static let lib = dlopen("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices", RTLD_LAZY)
    private static let read: GetFn? = lib.flatMap { dlsym($0, "DisplayServicesGetBrightness") }.map { unsafeBitCast($0, to: GetFn.self) }
    private static let write: SetFn? = lib.flatMap { dlsym($0, "DisplayServicesSetBrightness") }.map { unsafeBitCast($0, to: SetFn.self) }

    /// The built-in display, when it's on.
    private static var display: CGDirectDisplayID? {
        var ids = [CGDirectDisplayID](repeating: 0, count: 8)
        var count: UInt32 = 0
        CGGetActiveDisplayList(8, &ids, &count)
        return ids.prefix(Int(count)).first { CGDisplayIsBuiltin($0) != 0 }
    }

    static var available: Bool { read != nil && write != nil && level != nil }

    static var level: Float? {
        get {
            guard let read, let d = display else { return nil }
            var v: Float = 0
            return read(d, &v) == 0 ? v : nil
        }
        set {
            guard let write, let d = display, let v = newValue else { return }
            _ = write(d, v)
        }
    }
}
