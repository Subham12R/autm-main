import AppKit
import CoreGraphics
import Foundation
import Observation

/// A moment worth a two-line banner in the closed notch: the battery is full, a drive appeared, the
/// VPN connected, AirDrop delivered a file. It grows out of the notch, then settles back.
struct ActivityBanner: Equatable, Identifiable {
    enum Accessory: Equatable {
        case none
        case eject(URL)                      // a drive: eject it from here
        case value(String, tint: ActivityTint)          // "01:05", "100%"
        case reveal(URL)                     // an AirDropped file: show it in Finder
    }

    let id = UUID()
    var symbol: String
    var tint: ActivityTint
    var title: String
    var subtitle: String
    var accessory: Accessory = .none
    var seconds: TimeInterval = 4
}

enum ActivityTint: Equatable {
    case green, amber, blue, rose, white, violet
}

/// Things happening on the Mac that the closed notch shows: a call, the VPN, Focus, drives, AirDrop,
/// keeping awake. Polled gently (a few seconds) or pushed by macOS notifications; nothing leaves the Mac.
@Observable
final class ActivityCenter {
    static let shared = ActivityCenter()

    /// A call in progress (Zoom, Teams, Meet, FaceTime, Slack huddle), and since when.
    private(set) var call: (app: String, since: Date)?
    /// The VPN that's connected, and since when.
    private(set) var vpn: (name: String, since: Date)?
    /// The Focus that's on ("Do Not Disturb", "Work"), if Autm can read it (Full Disk Access).
    private(set) var focus: String?

    #if DEBUG
    /// UI audit: a call without a meeting window.
    func debugSetCall(_ c: (app: String, since: Date)?) { call = c }
    #endif
    /// The banner showing right now.
    private(set) var banner: ActivityBanner?

    @ObservationIgnored private var poller: Task<Void, Never>?
    @ObservationIgnored private var bannerTask: Task<Void, Never>?
    @ObservationIgnored private var observers: [NSObjectProtocol] = []
    @ObservationIgnored private var downloads: DispatchSourceFileSystemObject?
    @ObservationIgnored private var seenDownloads = Set<String>()
    @ObservationIgnored private var started = false

    func start() {
        guard !started else { return }
        started = true
        let ws = NSWorkspace.shared.notificationCenter
        observers.append(ws.addObserver(forName: NSWorkspace.didMountNotification, object: nil, queue: .main) { [weak self] n in
            let url = n.userInfo?[NSWorkspace.volumeURLUserInfoKey] as? URL
            MainActor.assumeIsolated { if let url { self?.mounted(url) } }
        })
        watchDownloads()
        poller = Task { [weak self] in
            while !Task.isCancelled {
                await self?.poll()
                try? await Task.sleep(for: .seconds(4))
            }
        }
    }

    /// Show a banner for a few seconds (a newer one replaces it).
    func show(_ b: ActivityBanner) {
        guard Appearance.shared.banners else { return }
        banner = b
        bannerTask?.cancel()
        bannerTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(b.seconds))
            guard !Task.isCancelled else { return }
            self?.banner = nil
        }
    }

    func dismissBanner() {
        bannerTask?.cancel()
        banner = nil
    }

    // MARK: Polling

    private func poll() async {
        let (callApp, vpnName, focusName) = await Task.detached(priority: .utility) {
            (Self.detectCall(), Self.connectedVPN(), Self.currentFocus())
        }.value
        if let callApp {
            if call?.app != callApp { call = (callApp, .now) }
        } else if call != nil {
            call = nil
        }
        if let vpnName {
            if vpn?.name != vpnName {
                vpn = (vpnName, .now)
                show(ActivityBanner(symbol: "network.badge.shield.half.filled", tint: .white, title: vpnName,
                                    subtitle: "VPN connected"))
            }
        } else if vpn != nil {
            vpn = nil
        }
        if focusName != focus {
            let was = focus
            focus = focusName
            if let focusName {
                show(ActivityBanner(symbol: "moon.fill", tint: .violet, title: focusName, subtitle: "Focus is on", seconds: 3))
            } else if was != nil {
                show(ActivityBanner(symbol: "moon", tint: .white, title: "Focus is off", subtitle: was ?? "", seconds: 2.5))
            }
        }
    }

    /// A meeting window: Zoom's meeting, a Teams call, a Google Meet tab, a FaceTime call, a Slack huddle.
    nonisolated static func detectCall() -> String? {
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
                as? [[String: Any]] else { return nil }
        for w in list {
            let owner = w[kCGWindowOwnerName as String] as? String ?? ""
            let name = w[kCGWindowName as String] as? String ?? ""
            switch owner {
            case "zoom.us" where name.hasPrefix("Zoom Meeting") || name.hasPrefix("Zoom Webinar") || name == "Meeting":
                return "Zoom"
            case "Microsoft Teams" where name.localizedCaseInsensitiveContains("meeting") || name.localizedCaseInsensitiveContains("call"):
                return "Teams"
            case "FaceTime" where !name.isEmpty && name != "FaceTime":
                return "FaceTime"
            case "Slack" where name.localizedCaseInsensitiveContains("huddle"):
                return "Slack"
            case "Discord" where name.localizedCaseInsensitiveContains("voice connected"):
                return "Discord"
            default:
                if name.hasPrefix("Meet - ") || name.hasPrefix("Meet – ") { return "Meet" }
            }
        }
        return nil
    }

    /// The first connected VPN macOS knows about (System Settings › VPN, IKEv2, WireGuard apps that
    /// register as network services).
    nonisolated static func connectedVPN() -> String? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/scutil")
        p.arguments = ["--nc", "list"]
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        p.waitUntilExit()
        let out = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        for line in out.split(separator: "\n") where line.contains("(Connected)") {
            if let a = line.firstIndex(of: "\""), let b = line[line.index(after: a)...].firstIndex(of: "\"") {
                return String(line[line.index(after: a)..<b])
            }
            return "VPN"
        }
        return nil
    }

    /// The Focus that's on, from macOS's own record of it (readable with Full Disk Access only).
    nonisolated static func currentFocus() -> String? {
        let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/DoNotDisturb/DB")
        guard let data = try? Data(contentsOf: dir.appendingPathComponent("Assertions.json")),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let records = (json["data"] as? [[String: Any]])?.first?["storeAssertionRecords"] as? [[String: Any]],
              let first = records.first else { return nil }
        let modeID = (first["assertionDetails"] as? [String: Any])?["assertionDetailsModeIdentifier"] as? String
        guard let modeID else { return "Focus" }
        if let cfg = try? Data(contentsOf: dir.appendingPathComponent("ModeConfigurations.json")),
           let j = try? JSONSerialization.jsonObject(with: cfg) as? [String: Any],
           let modes = (j["data"] as? [[String: Any]])?.first?["modeConfigurations"] as? [String: Any],
           let mode = (modes[modeID] as? [String: Any])?["mode"] as? [String: Any],
           let name = mode["name"] as? String {
            return name
        }
        return modeID.contains("default") ? "Do Not Disturb" : "Focus"
    }

    // MARK: Drives

    private func mounted(_ url: URL) {
        let keys: Set<URLResourceKey> = [.volumeIsRemovableKey, .volumeIsEjectableKey, .volumeIsInternalKey,
                                         .volumeAvailableCapacityKey, .volumeTotalCapacityKey, .volumeLocalizedNameKey]
        guard let v = try? url.resourceValues(forKeys: keys),
              v.volumeIsEjectable == true || v.volumeIsRemovable == true || v.volumeIsInternal == false else { return }
        let fmt = ByteCountFormatter()
        fmt.countStyle = .file
        let free = v.volumeAvailableCapacity.map { fmt.string(fromByteCount: Int64($0)) }
        let total = v.volumeTotalCapacity.map { fmt.string(fromByteCount: Int64($0)) }
        let detail = [free, total].allSatisfy { $0 != nil } ? "\(free!) available of \(total!)" : "Connected"
        show(ActivityBanner(symbol: "externaldrive.fill", tint: .amber, title: v.volumeLocalizedName ?? url.lastPathComponent,
                            subtitle: detail, accessory: .eject(url), seconds: 6))
    }

    func eject(_ url: URL) {
        dismissBanner()
        Task.detached {
            try? NSWorkspace.shared.unmountAndEjectDevice(at: url)
        }
    }

    /// AirDropped files already announced (by name), so a rename or a second look doesn't repeat it.
    @ObservationIgnored private var announced = Set<String>()

    // MARK: AirDrop

    /// AirDrop saves into Downloads; a new file there whose quarantine names AirDrop's sharing daemon
    /// is something that just arrived.
    private func watchDownloads() {
        let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Downloads")
        do {
            seenDownloads = Set(try FileManager.default.contentsOfDirectory(atPath: dir.path))
        } catch {   // Files & Folders › Downloads not allowed: AirDrop arrivals can't be seen
            FileLog.write("airdrop", "can't read Downloads (\((error as NSError).code)): allow it in Privacy & Security › Files & Folders")
        }
        let fd = open(dir.path, O_EVTONLY)
        guard fd >= 0 else { return }
        let src = DispatchSource.makeFileSystemObjectSource(fileDescriptor: fd, eventMask: .write, queue: .main)
        src.setEventHandler { [weak self] in
            MainActor.assumeIsolated { self?.downloadsChanged(dir) }
        }
        src.setCancelHandler { close(fd) }
        src.resume()
        downloads = src
    }

    private func downloadsChanged(_ dir: URL) {
        let now = Set((try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? [])
        let added = now.subtracting(seenDownloads)
        seenDownloads = now
        for name in added where !name.hasPrefix(".") && !name.hasSuffix(".download") && !name.hasSuffix(".crdownload") {
            let url = dir.appendingPathComponent(name)
            // sharingd tags the file a moment after it appears: look again before deciding it isn't AirDrop's
            Task { @MainActor [weak self] in
                for delay in [0.0, 0.6, 2.0, 5.0] {
                    try? await Task.sleep(for: .seconds(delay))
                    guard let self, !self.announced.contains(name) else { return }
                    if Self.quarantine(url).localizedCaseInsensitiveContains("sharingd") {
                        self.announced.insert(name)
                        FileLog.write("airdrop", "received a file")
                        self.show(ActivityBanner(symbol: "dot.radiowaves.left.and.right", tint: .blue, title: name,
                                                 subtitle: "Received with AirDrop", accessory: .reveal(url), seconds: 5))
                        return
                    }
                }
            }
        }
    }

    private static func quarantine(_ url: URL) -> String {
        let size = getxattr(url.path, "com.apple.quarantine", nil, 0, 0, 0)
        guard size > 0 else { return "" }
        var buf = [UInt8](repeating: 0, count: size)
        getxattr(url.path, "com.apple.quarantine", &buf, size, 0, 0)
        return String(decoding: buf, as: UTF8.self)
    }
}
