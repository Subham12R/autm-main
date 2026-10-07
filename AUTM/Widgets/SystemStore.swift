import Darwin
import Foundation
import IOKit.ps
import Observation

/// A Bluetooth device's battery: one part for a keyboard, left / right / case for AirPods.
nonisolated struct DeviceBattery: Identifiable, Equatable, Sendable {
    struct Part: Identifiable, Equatable, Sendable {
        var id: String { label }
        let label: String            // "", "L", "R", "Case"
        let percent: Int
        let symbol: String
    }
    var id: String { name }
    let name: String
    let parts: [Part]
}

struct BatteryInfo: Equatable {
    var percent: Int
    var charging: Bool
    var pluggedIn: Bool
}

/// CPU, memory, disk, network and battery. Samples every second only while someone is looking
/// (`watch`/`unwatch`); the battery is always followed so the closed notch can show charging.
@Observable
final class SystemStore {
    private(set) var cpu: Double = 0                 // 0...1
    private(set) var memoryUsed: UInt64 = 0          // bytes
    let memoryTotal = ProcessInfo.processInfo.physicalMemory
    private(set) var diskFree: Int64 = 0
    private(set) var diskTotal: Int64 = 0
    private(set) var netIn: Double = 0               // bytes/s
    private(set) var netOut: Double = 0
    private(set) var inHistory: [Double] = Array(repeating: 0, count: 40)
    private(set) var outHistory: [Double] = Array(repeating: 0, count: 40)
    private(set) var battery: BatteryInfo?
    // last 40 samples (one a second while visible), for the charts
    private(set) var cpuHistory: [Double] = []
    private(set) var memoryHistory: [Double] = []
    private(set) var batteryHistory: [Double] = []
    let chip: String = SystemStore.chipName()
    /// Connected Bluetooth devices that report a battery (AirPods, keyboards, mice).
    private(set) var devices: [DeviceBattery] = []
    @ObservationIgnored private var samples = 0

    /// Fired when the charger is plugged in (for the charging live activity).
    @ObservationIgnored var onPlugIn: ((BatteryInfo) -> Void)?

    @ObservationIgnored private var watchers = 0
    @ObservationIgnored private var sampler: Task<Void, Never>?
    @ObservationIgnored private var batteryPoll: Task<Void, Never>?
    @ObservationIgnored private var lastTicks: (busy: UInt64, total: UInt64)?
    @ObservationIgnored private var lastNet: (rx: UInt64, tx: UInt64, at: Date)?

    /// Re-read connected Bluetooth devices' batteries (~0.2 s, off the main thread).
    func refreshDevices() {
        Task { [weak self] in
            let found = await Task.detached(priority: .utility) { Self.bluetoothBatteries() }.value
            if found != self?.devices { self?.devices = found }
        }
    }

    func startBattery() {
        guard batteryPoll == nil else { return }
        readBattery()
        // macOS says when the power source changes (plugged in, a percent gone); the slow loop is a fallback
        let me = Unmanaged.passUnretained(self).toOpaque()
        if let source = IOPSNotificationCreateRunLoopSource({ ctx in
            guard let ctx else { return }
            let store = Unmanaged<SystemStore>.fromOpaque(ctx).takeUnretainedValue()
            MainActor.assumeIsolated { store.readBattery() }
        }, me)?.takeRetainedValue() {
            CFRunLoopAddSource(CFRunLoopGetMain(), source, .defaultMode)
        }
        batteryPoll = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(60))
                self?.readBattery()
            }
        }
    }

    func watch() {
        watchers += 1
        guard sampler == nil else { return }
        sampler = Task { [weak self] in
            while !Task.isCancelled {
                self?.sample()
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    func unwatch() {
        watchers = max(0, watchers - 1)
        if watchers == 0 {
            sampler?.cancel()
            sampler = nil
            lastNet = nil
        }
    }

    var summary: String {
        var parts = ["CPU at \(Int(cpu * 100)) percent",
                     "\(Self.bytes(memoryUsed)) of memory in use",
                     "\(Self.bytes(UInt64(max(diskFree, 0)))) free on disk"]
        if let b = battery {
            parts.append("battery \(b.percent) percent\(b.charging ? " and charging" : "")")
        }
        return parts.joined(separator: ", ")
    }

    // MARK: sampling

    func sample() {
        if let t = Self.cpuTicks() {
            if let last = lastTicks, t.total > last.total {
                cpu = Double(t.busy - last.busy) / Double(t.total - last.total)
            }
            lastTicks = t
        }
        memoryUsed = Self.memoryInUse()
        if let v = try? URL(fileURLWithPath: "/").resourceValues(forKeys: [
            .volumeAvailableCapacityForImportantUsageKey, .volumeTotalCapacityKey]) {
            diskFree = v.volumeAvailableCapacityForImportantUsage ?? 0
            diskTotal = Int64(v.volumeTotalCapacity ?? 0)
        }
        let now = Date.now
        let (rx, tx) = Self.netBytes()
        if let last = lastNet {
            let dt = max(now.timeIntervalSince(last.at), 0.1)
            // 32-bit interface counters wrap; a negative delta reads as zero
            netIn = rx >= last.rx ? Double(rx - last.rx) / dt : 0
            netOut = tx >= last.tx ? Double(tx - last.tx) / dt : 0
            inHistory = Array((inHistory + [netIn]).suffix(40))
            outHistory = Array((outHistory + [netOut]).suffix(40))
        }
        lastNet = (rx, tx, now)
        readBattery()
        cpuHistory = Array((cpuHistory + [cpu]).suffix(40))
        memoryHistory = Array((memoryHistory + [Double(memoryUsed) / Double(max(memoryTotal, 1))]).suffix(40))
        if let b = battery { batteryHistory = Array((batteryHistory + [Double(b.percent) / 100]).suffix(40)) }
        if samples % 30 == 0 { refreshDevices() }   // Bluetooth batteries: every 30 s while visible
        samples += 1
    }

    private func readBattery() {
        guard let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let list = IOPSCopyPowerSourcesList(info)?.takeRetainedValue() as? [CFTypeRef] else { return }
        for source in list {
            guard let d = IOPSGetPowerSourceDescription(info, source)?.takeUnretainedValue() as? [String: Any],
                  d[kIOPSTypeKey] as? String == kIOPSInternalBatteryType,
                  let current = d[kIOPSCurrentCapacityKey] as? Int,
                  let max = d[kIOPSMaxCapacityKey] as? Int, max > 0 else { continue }
            let plugged = d[kIOPSPowerSourceStateKey] as? String == kIOPSACPowerValue
            let next = BatteryInfo(percent: current * 100 / max,
                                   charging: d[kIOPSIsChargingKey] as? Bool ?? false,
                                   pluggedIn: plugged)
            if let old = battery, !old.pluggedIn, next.pluggedIn { onPlugIn?(next) }
            if next != battery { battery = next }
            return
        }
    }

    private static func cpuTicks() -> (busy: UInt64, total: UInt64)? {
        var load = host_cpu_load_info()
        var count = mach_msg_type_number_t(MemoryLayout<host_cpu_load_info>.stride / MemoryLayout<integer_t>.stride)
        let r = withUnsafeMutablePointer(to: &load) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                host_statistics(mach_host_self(), HOST_CPU_LOAD_INFO, $0, &count)
            }
        }
        guard r == KERN_SUCCESS else { return nil }
        let user = UInt64(load.cpu_ticks.0), system = UInt64(load.cpu_ticks.1)
        let idle = UInt64(load.cpu_ticks.2), nice = UInt64(load.cpu_ticks.3)
        return (user + system + nice, user + system + idle + nice)
    }

    /// Like Activity Monitor's "Memory Used": app memory + wired + compressed.
    private static func memoryInUse() -> UInt64 {
        var stats = vm_statistics64()
        var count = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.stride / MemoryLayout<integer_t>.stride)
        let r = withUnsafeMutablePointer(to: &stats) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                host_statistics64(mach_host_self(), HOST_VM_INFO64, $0, &count)
            }
        }
        guard r == KERN_SUCCESS else { return 0 }
        let page = UInt64(vm_kernel_page_size)
        let app = UInt64(stats.internal_page_count) - UInt64(min(stats.purgeable_count, stats.internal_page_count))
        return (app + UInt64(stats.wire_count) + UInt64(stats.compressor_page_count)) * page
    }

    /// Bytes in/out over all physical interfaces (en*).
    private static func netBytes() -> (UInt64, UInt64) {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let first = head else { return (0, 0) }
        defer { freeifaddrs(head) }
        var rx: UInt64 = 0, tx: UInt64 = 0
        for p in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let a = p.pointee
            guard let addr = a.ifa_addr, addr.pointee.sa_family == UInt8(AF_LINK),
                  String(cString: a.ifa_name).hasPrefix("en"),
                  let data = a.ifa_data?.assumingMemoryBound(to: if_data.self) else { continue }
            rx += UInt64(data.pointee.ifi_ibytes)
            tx += UInt64(data.pointee.ifi_obytes)
        }
        return (rx, tx)
    }

    /// From `system_profiler SPBluetoothDataType` (~0.2 s): connected devices with a battery level.
    nonisolated static func bluetoothBatteries() -> [DeviceBattery] {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/system_profiler")
        p.arguments = ["SPBluetoothDataType", "-json"]
        let out = Pipe()
        p.standardOutput = out
        p.standardError = Pipe()
        guard (try? p.run()) != nil else { return [] }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let bt = (json["SPBluetoothDataType"] as? [[String: Any]])?.first,
              let connected = bt["device_connected"] as? [[String: Any]] else { return [] }
        return connected.flatMap { $0 }.compactMap { name, value -> DeviceBattery? in
            guard let props = value as? [String: Any] else { return nil }
            let kind = (props["device_minorType"] as? String ?? "").lowercased()
            let main = kind.contains("keyboard") ? "keyboard" : kind.contains("mouse") ? "magicmouse"
                : kind.contains("headphones") || kind.contains("headset") ? "headphones" : "dot.radiowaves.left.and.right"
            let fields: [(String, String, String)] = [("device_batteryLevelMain", "", main),
                                                     ("device_batteryLevelLeft", "L", "airpod.left"),
                                                     ("device_batteryLevelRight", "R", "airpod.right"),
                                                     ("device_batteryLevelCase", "Case", "earbuds.case")]
            let parts = fields.compactMap { key, label, symbol -> DeviceBattery.Part? in
                guard let s = props[key] as? String, let n = Int(s.replacingOccurrences(of: "%", with: "")) else { return nil }
                return .init(label: label, percent: n, symbol: symbol)
            }
            return parts.isEmpty ? nil : DeviceBattery(name: name, parts: parts)
        }
        // AirPods can show up twice under one name (the case, and the buds with all three levels):
        // merge them, one ring per part
        .reduce(into: [DeviceBattery]()) { out, d in
            guard let i = out.firstIndex(where: { $0.name == d.name }) else { return out.append(d) }
            let have = Set(out[i].parts.map(\.label))
            out[i] = DeviceBattery(name: d.name, parts: out[i].parts + d.parts.filter { !have.contains($0.label) })
        }
        .map { d in
            let order = ["": 0, "L": 1, "R": 2, "Case": 3]
            return DeviceBattery(name: d.name, parts: d.parts.sorted { (order[$0.label] ?? 9) < (order[$1.label] ?? 9) })
        }
        .sorted { $0.name < $1.name }
    }

    /// "Apple M3 Pro"
    private static func chipName() -> String {
        var size = 0
        sysctlbyname("machdep.cpu.brand_string", nil, &size, nil, 0)
        var buf = [CChar](repeating: 0, count: max(size, 1))
        sysctlbyname("machdep.cpu.brand_string", &buf, &size, nil, 0)
        return String(cString: buf)
    }

    // MARK: formatting

    static func bytes(_ n: UInt64) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(n), countStyle: .memory)
    }

    /// "184K", "1.2M": fits a narrow card ("184 KB/s ↑ 344 KB/s" didn't).
    static func compactRate(_ bytesPerSecond: Double) -> String {
        let b = max(bytesPerSecond, 0)
        switch b {
        case ..<1024: return "\(Int(b))B"
        case ..<(1024 * 1024): return "\(Int(b / 1024))K"
        case ..<(1024 * 1024 * 10): return String(format: "%.1fM", b / 1024 / 1024)
        default: return "\(Int(b / 1024 / 1024))M"
        }
    }

    static func rate(_ bytesPerSecond: Double) -> String {
        let f = ByteCountFormatter()
        f.countStyle = .binary
        f.allowsNonnumericFormatting = false          // "0 KB", not "Zero KB"
        return f.string(fromByteCount: Int64(bytesPerSecond)) + "/s"
    }
}
