import Foundation
import os

/// Owns the backend process + client and routes protocol messages into the notch.
final class BackendBridge {
    private let process = BackendProcess()
    private let client = BackendClient()
    private let feed: TaskFeed
    private let state: NotchState
    private let permissions: PermissionCenter
    private let log = Logger(subsystem: "autm", category: "bridge")

    init(feed: TaskFeed, state: NotchState, permissions: PermissionCenter) {
        self.feed = feed
        self.state = state
        self.permissions = permissions
    }

    func start() {
        client.onMessage = { [weak self] env in self?.route(env) }
        client.onDisconnect = { [weak self] in self?.state.backendConnected = false }
        client.permissions = { [permissions] in permissions.snapshot }
        permissions.onChange = { [weak self] snapshot in
            guard let self, self.state.backendConnected else { return }   // hello carries it otherwise
            self.client.send(.permissionStatus(snapshot))
        }

        // dev: connect to a backend started by hand (scripts/dev.sh backend)
        let port = UserDefaults.standard.integer(forKey: "AUTMBackendPort")
        if port > 0 {
            let token = UserDefaults.standard.string(forKey: "AUTMBackendToken") ?? "dev"
            client.connect(to: .init(port: port, token: token))
            return
        }
        process.onLaunch = { [weak self] endpoint in self?.client.connect(to: endpoint) }
        process.start()
    }

    func stop() {
        client.disconnect()
        process.stop()
    }

    private func route(_ env: Envelope) {
        switch env.message {
        case .helloAck(let ack):
            log.info("connected to backend \(ack.backendVersion, privacy: .public)")
            state.backendConnected = true

        case .uiState(let ui):
            let ms = (Date().timeIntervalSince1970 - env.ts) * 1000
            log.info("ui_state \(ui.state.rawValue, privacy: .public) latency \(ms, format: .fixed(precision: 1))ms")
            feed.show(ui.state, label: ui.label, expand: ui.expand ?? false)

        case .taskStarted(let t):
            feed.started(label: t.label, bundleID: t.app?.bundleId, activity: t.activity)
        case .taskProgress(let p):
            feed.progress(activity: p.activity, bundleID: p.app?.bundleId)
        case .taskFinished(let f):
            feed.finished(ok: f.ok, summary: f.summary)

        case .getTree, .getScreenshot, .act:
            // desktop control lands in M6
            client.send(.error(ErrorPayload(code: .unsupported, message: "\(env.message.type) is not implemented yet")),
                        replyTo: env.id)

        case .speak(let s):
            log.info("speak (v1.1, ignored): \(s.text, privacy: .public)")
        case .error(let e):
            log.warning("backend error \(e.code.rawValue, privacy: .public): \(e.message, privacy: .public)")

        case .hello, .userTask, .voiceState, .tree, .screenshot, .actResult, .permissionStatus, .unknown:
            log.warning("unexpected \(env.message.type, privacy: .public) from backend")
        }
    }
}
