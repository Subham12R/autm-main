import Foundation
import Observation

/// Live permission status. macOS sends no notification when these change, so it polls.
@Observable
final class PermissionCenter {
    private(set) var statuses: [Permission: Permission.Status] = [:]
    /// Screen Recording often only reads as granted after a relaunch.
    private(set) var requestedScreenRecording = false

    @ObservationIgnored private var observers: [(Permissions) -> Void] = []
    @ObservationIgnored private var poll: Task<Void, Never>?

    /// Called with the protocol snapshot whenever any status changes.
    func observe(_ handler: @escaping (Permissions) -> Void) {
        observers.append(handler)
    }

    init() {
        refresh()
        Task { await ScreenAccess.probe(); refresh() }       // allowed earlier, before this launch
    }

    func status(_ p: Permission) -> Permission.Status { statuses[p] ?? .notDetermined }

    var allRequiredGranted: Bool {
        Permission.allCases.filter(\.isRequired).allSatisfy { status($0) == .granted }
    }

    var allGranted: Bool { Permission.relevant.allSatisfy { status($0) == .granted } }

    /// What the backend sees (`hello.permissions`, `permission_status`).
    var snapshot: Permissions {
        Permissions(accessibility: status(.accessibility) == .granted,
                    screenRecording: status(.screenRecording) == .granted,
                    microphone: status(.microphone) == .granted,
                    speech: status(.speech) == .granted)
    }

    func request(_ p: Permission) {
        if p == .screenRecording { requestedScreenRecording = true }
        defer { if p == .screenRecording { Task { await ScreenAccess.probe(); refresh() } } }
        p.request()
        refresh()
    }

    func refresh() {
        let now = Dictionary(uniqueKeysWithValues: Permission.allCases.map { ($0, $0.currentStatus) })
        guard now != statuses else { return }
        statuses = now
        observers.forEach { $0(snapshot) }
    }

    func startPolling(every seconds: Double = 1.5) {
        poll?.cancel()
        poll = Task { [weak self] in
            while !Task.isCancelled {
                if self?.status(.screenRecording) != .granted { await ScreenAccess.probe() }
                self?.refresh()
                try? await Task.sleep(for: .seconds(seconds))
            }
        }
    }
}
