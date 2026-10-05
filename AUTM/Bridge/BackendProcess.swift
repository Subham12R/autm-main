import Foundation
import os

/// Spawns `python -m autm` and restarts it with backoff whenever it exits.
/// Release builds run the Python embedded in the app (`Resources/python`, `Resources/backend`, made by
/// scripts/bundle.sh); dev builds run the repo's backend through uv.
final class BackendProcess {
    struct Endpoint: Equatable {
        let port: Int
        let token: String
    }

    /// Called on every (re)launch with the new port and token.
    var onLaunch: ((Endpoint) -> Void)?

    nonisolated private static let log = Logger(subsystem: "autm", category: "backend")
    private var process: Process?
    private var launchedAt = Date()
    private var failures = 0
    private var stopped = true

    func start() {
        stopped = false
        launch()
    }

    func stop() {
        stopped = true
        process?.terminate()
        process = nil
    }

    private func launch() {
        guard !stopped else { return }
        guard let command = Self.command() else {
            Self.log.error("no backend: not a bundled build and uv not found (set AUTM_UV or install uv)")
            return
        }
        let endpoint = Endpoint(port: Self.freePort() ?? Int.random(in: 49152...65000),
                                token: UUID().uuidString)

        let p = Process()
        p.executableURL = command.executable
        p.arguments = command.arguments
        p.currentDirectoryURL = command.directory
        var env = ProcessInfo.processInfo.environment
        env.merge(command.environment) { _, new in new }
        env["AUTM_PORT"] = String(endpoint.port)
        env["AUTM_TOKEN"] = endpoint.token
        env["AUTM_PARENT_PID"] = String(ProcessInfo.processInfo.processIdentifier)
        env["PYTHONUNBUFFERED"] = "1"
        // GUI apps get a minimal PATH; uv needs to find a Python
        env["PATH"] = ["/opt/homebrew/bin", NSHomeDirectory() + "/.local/bin", env["PATH"] ?? "/usr/bin:/bin"]
            .joined(separator: ":")
        // dev: -AUTMBackendEnv "AUTM_DEMO=1,OTHER=x"
        for pair in (UserDefaults.standard.string(forKey: "AUTMBackendEnv") ?? "").split(separator: ",") {
            let kv = pair.split(separator: "=", maxSplits: 1).map(String.init)
            if kv.count == 2 { env[kv[0]] = kv[1] }
        }
        p.environment = env

        let out = Pipe()
        p.standardOutput = out
        p.standardError = out
        out.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            guard !data.isEmpty, let text = String(data: data, encoding: .utf8) else { return }
            for line in text.split(whereSeparator: \.isNewline) {
                Self.log.info("py | \(line, privacy: .public)")
            }
        }
        p.terminationHandler = { [weak self] proc in
            let status = proc.terminationStatus
            out.fileHandleForReading.readabilityHandler = nil
            Task { @MainActor in self?.exited(status) }
        }

        do {
            try p.run()
        } catch {
            Self.log.error("failed to launch backend: \(error.localizedDescription, privacy: .public)")
            FileLog.write("backend", "failed to launch: \(error.localizedDescription)")
            exited(-1)
            return
        }
        process = p
        launchedAt = Date()
        Self.log.info("backend launched pid \(p.processIdentifier) on port \(endpoint.port)")
        FileLog.write("backend", "launched pid \(p.processIdentifier)")
        onLaunch?(endpoint)
    }

    private func exited(_ status: Int32) {
        process = nil
        guard !stopped else { return }
        if Date().timeIntervalSince(launchedAt) > 10 { failures = 0 }   // it had been healthy
        let delay = min(10, pow(2, Double(failures)))                  // 1, 2, 4, 8, 10 ...
        failures += 1
        Self.log.warning("backend exited (\(status)); restarting in \(delay)s")
        FileLog.write("backend", "exited (\(status)); restarting in \(delay)s")
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            self?.launch()
        }
    }

    // MARK: Helpers

    private struct Command {
        let executable: URL
        let arguments: [String]
        let directory: URL
        var environment: [String: String] = [:]
    }

    /// The embedded runtime when this is a bundled build (and no dev override), else uv + the repo.
    private static func command() -> Command? {
        if UserDefaults.standard.string(forKey: "AUTMBackendDir") == nil, let bundled = bundledCommand() {
            return bundled
        }
        guard let uv = findUV() else { return nil }
        let dir = backendDir
        return Command(executable: uv, arguments: ["run", "--project", dir.path, "python", "-m", "autm"], directory: dir)
    }

    private static func bundledCommand() -> Command? {
        guard let resources = Bundle.main.resourceURL else { return nil }
        let python = resources.appendingPathComponent("python/bin/python3")
        let backend = resources.appendingPathComponent("backend")
        guard FileManager.default.isExecutableFile(atPath: python.path),
              FileManager.default.fileExists(atPath: backend.appendingPathComponent("autm").path) else { return nil }
        return Command(executable: python, arguments: ["-m", "autm"], directory: backend, environment: [
            "PYTHONHOME": resources.appendingPathComponent("python").path,
            "PYTHONPATH": backend.path,
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",      // the bundle is signed; never write into it
        ])
    }

    /// `-AUTMBackendDir` override, else the repo's `backend/` (dev builds run from the source tree).
    private static var backendDir: URL {
        if let custom = UserDefaults.standard.string(forKey: "AUTMBackendDir") {
            return URL(fileURLWithPath: custom)
        }
        return URL(fileURLWithPath: #filePath)        // <repo>/AUTM/Bridge/BackendProcess.swift
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("backend")
    }

    private static func findUV() -> URL? {
        let candidates = [ProcessInfo.processInfo.environment["AUTM_UV"],
                          NSHomeDirectory() + "/.local/bin/uv",
                          "/opt/homebrew/bin/uv",
                          "/usr/local/bin/uv"]
        return candidates.compactMap { $0 }
            .first { FileManager.default.isExecutableFile(atPath: $0) }
            .map { URL(fileURLWithPath: $0) }
    }

    /// Ask the kernel for an unused loopback port.
    private static func freePort() -> Int? {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return nil }
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        addr.sin_port = 0
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let ok = withUnsafeMutablePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, len) == 0 && getsockname(fd, $0, &len) == 0
            }
        }
        return ok ? Int(UInt16(bigEndian: addr.sin_port)) : nil
    }
}
