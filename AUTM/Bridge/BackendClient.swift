import Foundation
import os

/// WebSocket client for the backend. Sends `hello` on every connect, reconnects with
/// backoff, and never lets a bad frame through (malformed input is logged and dropped).
final class BackendClient {
    var onMessage: ((Envelope) -> Void)?
    var onDisconnect: (() -> Void)?
    /// Permission snapshot sent in every `hello`.
    var permissions: () -> Permissions = {
        Permissions(accessibility: false, screenRecording: false, microphone: false, speech: false)
    }

    private let log = Logger(subsystem: "autm", category: "bridge")
    private let session = URLSession(configuration: .ephemeral)
    private var task: URLSessionWebSocketTask?
    private var endpoint: BackendProcess.Endpoint?
    private var generation = 0      // bumps on every (re)connect; stale loops exit
    private var attempt = 0

    func connect(to endpoint: BackendProcess.Endpoint) {
        self.endpoint = endpoint
        attempt = 0
        open()
    }

    func disconnect() {
        endpoint = nil
        generation += 1
        task?.cancel(with: .goingAway, reason: nil)
        task = nil
    }

    func send(_ message: Message, replyTo: String? = nil, id: String = UUID().uuidString) {
        guard let task else { return }
        do {
            let data = try JSONEncoder().encode(Envelope(message, replyTo: replyTo, id: id))
            task.send(.string(String(decoding: data, as: UTF8.self))) { [log] error in
                guard let error else { return }
                // hello fails routinely while the backend is still starting; the receive loop retries
                if case .hello = message {
                    log.debug("hello not sent yet: \(error.localizedDescription, privacy: .public)")
                } else {
                    log.error("send \(message.type, privacy: .public) failed: \(error.localizedDescription, privacy: .public)")
                }
            }
        } catch {
            log.error("encode \(message.type, privacy: .public) failed: \(error.localizedDescription, privacy: .public)")
        }
    }

    // MARK: Connection

    private func open() {
        guard let endpoint else { return }
        generation += 1
        let gen = generation
        task?.cancel(with: .goingAway, reason: nil)

        var url = URLComponents()
        url.scheme = "ws"
        url.host = "127.0.0.1"
        url.port = endpoint.port
        url.path = "/ws"
        url.queryItems = [URLQueryItem(name: "token", value: endpoint.token)]
        let t = session.webSocketTask(with: url.url!)
        t.maximumMessageSize = 64 * 1024 * 1024          // recordings and screen text can be large
        task = t
        t.resume()

        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "dev"
        send(.hello(Hello(appVersion: version, protocol: Envelope.protocolVersion, permissions: permissions())))

        Task { [weak self] in
            while let self, gen == self.generation {
                do {
                    let frame = try await t.receive()
                    self.attempt = 0
                    self.handle(frame)
                } catch {
                    self.dropped(gen, error)
                    return
                }
            }
        }
    }

    private func handle(_ frame: URLSessionWebSocketTask.Message) {
        let data: Data
        switch frame {
        case .string(let s): data = Data(s.utf8)
        case .data(let d): data = d
        @unknown default: return
        }
        do {
            let env = try JSONDecoder().decode(Envelope.self, from: data)
            if case .unknown(let type) = env.message {
                log.info("ignoring unknown message type \(type, privacy: .public)")
                return
            }
            onMessage?(env)
        } catch {
            log.warning("dropping malformed frame (\(data.count) bytes): \(String(describing: error), privacy: .public)")
        }
    }

    private func dropped(_ gen: Int, _ error: Error) {
        guard gen == generation, endpoint != nil else { return }
        onDisconnect?()
        let delay = min(2, 0.25 * pow(2, Double(attempt)))   // backend may still be starting
        attempt += 1
        if attempt == 1 || attempt % 10 == 0 {
            log.info("not connected (\(error.localizedDescription, privacy: .public)); retrying in \(delay)s")
        }
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            guard let self, gen == self.generation else { return }
            self.open()
        }
    }
}
