import AppKit
import CoreAudio
import Foundation
import Observation

/// Where sound goes: the Mac's output devices (speakers, AirPods, a display, AirPlay targets macOS
/// lists), switchable; plus Music's own AirPlay speakers with their volume ("Living Room" −/+).
@Observable
final class AudioOutputStore {
    struct Device: Identifiable, Equatable {
        let id: AudioDeviceID
        let name: String
        let transport: UInt32

        var symbol: String {
            switch transport {
            case kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE:
                name.localizedCaseInsensitiveContains("airpods") ? "airpods" : "headphones"
            case kAudioDeviceTransportTypeAirPlay: "airplayaudio"
            case kAudioDeviceTransportTypeHDMI, kAudioDeviceTransportTypeDisplayPort: "tv"
            case kAudioDeviceTransportTypeUSB: "cable.connector"
            default: "laptopcomputer"
            }
        }
    }

    struct Speaker: Identifiable, Equatable {
        var id: String { name }
        let name: String
        var selected: Bool
        var volume: Int
        var kind: String          // "Apple TV", "HomePod", "computer"...
    }

    private(set) var devices: [Device] = []
    private(set) var current: AudioDeviceID = 0
    /// Music's AirPlay speakers (empty unless Music is running).
    private(set) var speakers: [Speaker] = []

    func refresh() {
        devices = Self.outputDevices()
        current = Self.defaultOutput()
        loadSpeakers()
    }

    func select(_ d: Device) {
        var id = d.id
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectSetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil,
                                   UInt32(MemoryLayout<AudioDeviceID>.size), &id)
        current = Self.defaultOutput()
    }

    // MARK: Music's AirPlay speakers

    private func loadSpeakers() {
        guard NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.Music").first != nil else {
            speakers = []
            return
        }
        Self.script("""
            tell application "Music"
                set out to {}
                repeat with d in AirPlay devices
                    set end of out to {name of d, selected of d, sound volume of d, kind of d as text}
                end repeat
                return out
            end tell
            """) { [weak self] d in
            guard let d else { return }
            var list: [Speaker] = []
            for i in stride(from: 1, through: d.numberOfItems, by: 1) {
                guard let r = d.atIndex(i), r.numberOfItems >= 4 else { continue }
                list.append(Speaker(name: r.atIndex(1)?.stringValue ?? "", selected: r.atIndex(2)?.booleanValue ?? false,
                                    volume: Int(r.atIndex(3)?.int32Value ?? 0), kind: r.atIndex(4)?.stringValue ?? ""))
            }
            self?.speakers = list
        }
    }

    func toggle(_ s: Speaker) {
        let q = s.name.replacingOccurrences(of: "\"", with: "\\\"")
        Self.script("tell application \"Music\" to set selected of AirPlay device \"\(q)\" to \(!s.selected)") { [weak self] _ in
            self?.loadSpeakers()
        }
    }

    func nudge(_ s: Speaker, by delta: Int) {
        let v = max(0, min(100, s.volume + delta))
        if let i = speakers.firstIndex(of: s) { speakers[i].volume = v }
        let q = s.name.replacingOccurrences(of: "\"", with: "\\\"")
        Self.script("tell application \"Music\" to set sound volume of AirPlay device \"\(q)\" to \(v)") { _ in }
    }

    private static let queue = DispatchQueue(label: "autm.audio-output")

    private static func script(_ source: String, then: @escaping @MainActor (NSAppleEventDescriptor?) -> Void) {
        queue.async {
            var error: NSDictionary?
            let r = NSAppleScript(source: source)?.executeAndReturnError(&error)
            DispatchQueue.main.async { MainActor.assumeIsolated { then(r) } }
        }
    }

    // MARK: Core Audio

    static func defaultOutput() -> AudioDeviceID {
        var id = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return id
    }

    static func outputDevices() -> [Device] {
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr else { return [] }
        return ids.compactMap { id in
            guard hasOutput(id) else { return nil }
            let name = string(id, kAudioObjectPropertyName) ?? "Output"
            guard !name.contains("CADefaultDeviceAggregate"), !name.hasPrefix("Autm ") else { return nil }
            return Device(id: id, name: name, transport: uint(id, kAudioDevicePropertyTransportType) ?? 0)
        }
    }

    private static func hasOutput(_ id: AudioDeviceID) -> Bool {
        var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams, mScope: kAudioObjectPropertyScopeOutput,
                                              mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        return AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr && size > 0
    }

    private static func string(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String? {
        var addr = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr else { return nil }
        return value?.takeRetainedValue() as String?
    }

    private static func uint(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32? {
        var addr = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr else { return nil }
        return value
    }
}
