import AppKit
import AudioToolbox
import CoreAudio
import Observation

/// Per-app volume: the apps playing sound right now, each with its own level. Moving an app below
/// 100% puts a Core Audio process tap on it (macOS 14.2+): its sound is muted at the source and
/// played again, scaled, through a private aggregate device on the current output. Back at 100%
/// the tap is removed and the app plays on its own again. macOS asks once to let Autm capture audio.
@Observable
final class AppVolumeStore {
    struct App: Identifiable, Equatable {
        let id: AudioObjectID            // the process object
        let pid: pid_t
        let bundleID: String
        let name: String
        var level: Float                 // 0...1 (1 = untouched)
        var playing: Bool
    }

    private(set) var apps: [App] = []
    private(set) var unsupported = false
    private(set) var lastError: String?
    @ObservationIgnored private var taps: [AudioObjectID: AppTap] = [:]
    @ObservationIgnored private var levels: [String: Float] = [:]       // by bundle id, kept while Autm runs

    func refresh() {
        guard #available(macOS 14.2, *) else { unsupported = true; return }
        let ids = Self.processObjects()
        let mine = ProcessInfo.processInfo.processIdentifier
        var list: [App] = []
        for id in ids {
            guard let pid = Self.pid(id), pid != mine else { continue }
            let playing = Self.isRunningOutput(id)
            guard playing || taps[id] != nil else { continue }
            let running = NSRunningApplication(processIdentifier: pid)
            // helper processes (Safari's WebContent, Chrome Helper) belong to their app
            let bundle = Self.bundleID(id) ?? running?.bundleIdentifier ?? "pid.\(pid)"
            let owner = Self.ownerApp(for: running, bundle: bundle)
            let name = owner?.localizedName ?? running?.localizedName ?? Self.readable(bundle)
            let key = owner?.bundleIdentifier ?? bundle
            list.append(App(id: id, pid: pid, bundleID: key, name: name, level: levels[key] ?? 1, playing: playing))
        }
        // one row per app: helpers merge into their app (the first process stands for all)
        var seen = Set<String>()
        apps = list.filter { seen.insert($0.bundleID).inserted }.sorted { $0.name < $1.name }
    }

    func set(_ app: App, level: Float) {
        guard #available(macOS 14.2, *) else { return }
        let v = max(0, min(1, level))
        levels[app.bundleID] = v
        if let i = apps.firstIndex(where: { $0.bundleID == app.bundleID }) { apps[i].level = v }
        // every process of this app (helpers too)
        let pids = Set(NSRunningApplication.runningApplications(withBundleIdentifier: app.bundleID).map(\.processIdentifier))
        let objects = Self.processObjects().filter { obj in
            guard let pid = Self.pid(obj) else { return false }
            return obj == app.id || pids.contains(pid) || Self.ownerApp(for: NSRunningApplication(processIdentifier: pid),
                                                                          bundle: Self.bundleID(obj) ?? "")?.bundleIdentifier == app.bundleID
        }
        for obj in objects {
            if v >= 0.999 {
                taps[obj]?.stop()
                taps[obj] = nil
            } else if let tap = taps[obj] {
                tap.gain = v
            } else {
                do {
                    let tap = try AppTap(process: obj, gain: v)
                    taps[obj] = tap
                    lastError = nil
                } catch {
                    lastError = "Allow Autm to capture audio (System Settings › Privacy & Security › Audio Capture)"
                    NSLog("app volume: \(error)")
                }
            }
        }
    }

    // MARK: Core Audio queries

    static func processObjects() -> [AudioObjectID] {
        guard #available(macOS 14.2, *) else { return [] }
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyProcessObjectList,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr else { return [] }
        return ids
    }

    static func pid(_ id: AudioObjectID) -> pid_t? {
        guard #available(macOS 14.2, *) else { return nil }
        var addr = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyPID, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var pid: pid_t = 0
        var size = UInt32(MemoryLayout<pid_t>.size)
        return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &pid) == noErr ? pid : nil
    }

    static func isRunningOutput(_ id: AudioObjectID) -> Bool {
        guard #available(macOS 14.2, *) else { return false }
        var addr = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyIsRunningOutput, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var v: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &v) == noErr && v != 0
    }

    static func bundleID(_ id: AudioObjectID) -> String? {
        guard #available(macOS 14.2, *) else { return nil }
        var addr = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyBundleID, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr else { return nil }
        let s = value?.takeRetainedValue() as String?
        return s?.isEmpty == false ? s : nil
    }

    /// The app a helper process belongs to ("com.google.Chrome.helper" -> Chrome), by bundle id prefix
    /// or by the .app it runs from.
    static func ownerApp(for running: NSRunningApplication?, bundle: String) -> NSRunningApplication? {
        if let running, running.activationPolicy == .regular { return running }
        let apps = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular }
        if let path = running?.bundleURL?.path,
           let owner = apps.first(where: { app in app.bundleURL.map { path.hasPrefix($0.path + "/") } ?? false }) {
            return owner
        }
        if bundle == "com.apple.WebKit.WebContent" || bundle.hasPrefix("com.apple.WebKit") {
            return apps.first { $0.bundleIdentifier == "com.apple.Safari" }
        }
        if let app = apps.first(where: { app in app.bundleIdentifier.map { bundle.hasPrefix($0 + ".") } ?? false }) {
            return app
        }
        // a helper with its own id (Dia's "company.thebrowser.browser.helper"): the one app from that vendor
        let vendor = bundle.split(separator: ".").prefix(2).joined(separator: ".")
        let same = apps.filter { $0.bundleIdentifier?.hasPrefix(vendor + ".") ?? false }
        return same.count == 1 ? same[0] : nil
    }

    /// A name for a process with no app to name it: "company.thebrowser.browser.helper" -> "Browser Helper".
    static func readable(_ bundle: String) -> String {
        let parts = bundle.split(separator: ".").dropFirst(2).map { $0.prefix(1).uppercased() + $0.dropFirst() }
        return parts.isEmpty ? bundle : parts.joined(separator: " ")
    }
}

/// One app's sound, tapped and replayed at `gain`.
@available(macOS 14.2, *)
final class AppTap {
    nonisolated(unsafe) var gain: Float
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var aggregateID = AudioObjectID(kAudioObjectUnknown)
    private var procID: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "autm.app-volume", qos: .userInteractive)

    init(process: AudioObjectID, gain: Float) throws {
        self.gain = gain
        let desc = CATapDescription(stereoMixdownOfProcesses: [process])
        desc.uuid = UUID()
        desc.muteBehavior = .mutedWhenTapped
        desc.isPrivate = true
        var tap = AudioObjectID(kAudioObjectUnknown)
        try check(AudioHardwareCreateProcessTap(desc, &tap), "create tap")
        tapID = tap

        let output = AudioOutputStore.defaultOutput()
        guard let outputUID = Self.uid(output) else { throw NSError(domain: "autm.volume", code: 1) }
        let agg: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Autm App Volume",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: outputUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outputUID]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapDriftCompensationKey: true, kAudioSubTapUIDKey: desc.uuid.uuidString]],
        ]
        var aggregate = AudioObjectID(kAudioObjectUnknown)
        do {
            try check(AudioHardwareCreateAggregateDevice(agg as CFDictionary, &aggregate), "create aggregate")
        } catch {
            AudioHardwareDestroyProcessTap(tapID)
            throw error
        }
        aggregateID = aggregate

        var proc: AudioDeviceIOProcID?
        let status = AudioDeviceCreateIOProcIDWithBlock(&proc, aggregate, queue) { [weak self] _, input, _, output, _ in
            guard let self else { return }
            Self.copy(UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input)),
                      to: UnsafeMutableAudioBufferListPointer(output), gain: self.gain)
        }
        try check(status, "io proc")
        procID = proc
        try check(AudioDeviceStart(aggregate, proc), "start")
    }

    func stop() {
        if let procID {
            AudioDeviceStop(aggregateID, procID)
            AudioDeviceDestroyIOProcID(aggregateID, procID)
        }
        procID = nil
        if aggregateID != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(aggregateID) }
        if tapID != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tapID) }
        aggregateID = AudioObjectID(kAudioObjectUnknown)
        tapID = AudioObjectID(kAudioObjectUnknown)
    }

    deinit { stop() }

    /// Float samples from the tap to the output, scaled; interleaved or not on either side.
    private static func copy(_ inp: UnsafeMutableAudioBufferListPointer, to out: UnsafeMutableAudioBufferListPointer, gain: Float) {
        // zero the output first (it may have more buffers than the tap)
        for b in out { if let d = b.mData { memset(d, 0, Int(b.mDataByteSize)) } }
        guard let first = inp.first, first.mData != nil else { return }
        let inChannels = inp.count == 1 ? Int(first.mNumberChannels) : inp.count
        let outChannels = out.count == 1 ? Int(out[0].mNumberChannels) : out.count
        let frames = Int(first.mDataByteSize) / MemoryLayout<Float>.size / (inp.count == 1 ? max(1, inChannels) : 1)
        func sample(_ c: Int, _ f: Int) -> Float {
            let c = min(c, inChannels - 1)
            if inp.count == 1 { return first.mData!.assumingMemoryBound(to: Float.self)[f * inChannels + c] }
            guard let d = inp[c].mData else { return 0 }
            return d.assumingMemoryBound(to: Float.self)[f]
        }
        for c in 0..<outChannels {
            for f in 0..<frames {
                let v = sample(c, f) * gain
                if out.count == 1 {
                    guard let d = out[0].mData, (f * outChannels + c) * 4 < Int(out[0].mDataByteSize) else { continue }
                    d.assumingMemoryBound(to: Float.self)[f * outChannels + c] = v
                } else {
                    guard let d = out[c].mData, f * 4 < Int(out[c].mDataByteSize) else { continue }
                    d.assumingMemoryBound(to: Float.self)[f] = v
                }
            }
        }
    }

    private static func uid(_ device: AudioDeviceID) -> String? {
        var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyDeviceUID, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(device, &addr, 0, nil, &size, &value) == noErr else { return nil }
        return value?.takeRetainedValue() as String?
    }
}

private func check(_ status: OSStatus, _ what: String) throws {
    guard status == noErr else { throw NSError(domain: "autm.volume", code: Int(status), userInfo: [NSLocalizedDescriptionKey: what]) }
}
