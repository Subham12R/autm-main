import AppKit
import Observation
import ServiceManagement

/// What the Settings window shows. Backend data arrives as `settings_info` (after any
/// `settings_action`, including the refresh sent when the window opens).
@Observable
final class SettingsModel {
    var info: SettingsInfo?
    var message: String?
    var busy = false
    var launchAtLogin = SMAppService.mainApp.status == .enabled

    @ObservationIgnored var send: ((Message) -> Void)?
    /// Send and wait for the backend's answer (Test buttons).
    @ObservationIgnored var request: ((Message) async -> Message?)?

    /// Settings › Test: reach a provider (and list its models).
    func test(_ provider: Provider, area: String) async -> ProviderResult {
        guard let request else { return ProviderResult(ok: false, message: "Autm's backend isn't running", models: nil, ms: nil) }
        if case .providerResult(let r)? = await request(.testProvider(TestProvider(provider: provider, area: area))) { return r }
        return ProviderResult(ok: false, message: "No answer from Autm's backend", models: nil, ms: nil)
    }
    @ObservationIgnored private var messageClear: Task<Void, Never>?

    static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
    }

    /// The commit this build was made from (CI writes it); "dev" for local Xcode builds.
    static var buildSHA: String {
        Bundle.main.object(forInfoDictionaryKey: "AUTMBuildSHA") as? String ?? "dev"
    }

    static var shortSHA: String { String(buildSHA.prefix(7)) }

    func refresh() { perform(.refresh) }

    func perform(_ action: SettingsActionKind, name: String? = nil, value: Bool? = nil) {
        guard let send else { return }
        busy = action != .refresh
        send(.settingsAction(SettingsAction(action: action, name: name, value: value)))
    }

    func received(_ info: SettingsInfo) {
        self.info = info
        busy = false
        if let m = info.message {
            message = m
            messageClear?.cancel()
            messageClear = Task { [weak self] in
                try? await Task.sleep(for: .seconds(5))
                guard !Task.isCancelled else { return }
                self?.message = nil
            }
        }
    }

    func setLaunchAtLogin(_ on: Bool) {
        do {
            if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
        } catch {
            message = "Couldn't change Launch at login: \(error.localizedDescription)"
        }
        launchAtLogin = SMAppService.mainApp.status == .enabled
    }

    func openDataFolder() {
        let path = info?.dataDir ?? (NSHomeDirectory() + "/Library/Application Support/Autm")
        try? FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }
}
