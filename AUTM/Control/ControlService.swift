import AppKit
import ApplicationServices
import Foundation

/// Turns desktop-control requests into replies: get_tree -> tree, act -> act_result,
/// get_screenshot -> screenshot; failures -> error (spec 9 timeouts: 5 s, 5 s, 10 s).
nonisolated enum ControlService {
    static func reply(to message: Message) async -> Message {
        switch message {
        case .getTree(let req):
            return await run(timeout: 5) {
                let snap = try AXTree.snapshot(app: req.app, maxDepth: req.maxDepth, maxNodes: req.maxNodes,
                                               includeMenus: req.includeMenus ?? false)
                return .tree(Tree(app: snap.bundleID, nodes: snap.nodes))
            }
        case .act(let act):
            if act.requiresConfirm == true {
                // BackendBridge asks first and strips the flag; reaching here means it wasn't asked
                return .actResult(ActResult(ok: false, error: "needs_confirmation: this step needs your OK"))
            }
            let reply = await run(timeout: 5) {
                try await Actions.perform(act)
                return .actResult(ActResult(ok: true))
            }
            if case .error(let e) = reply {
                return .actResult(ActResult(ok: false, error: "\(e.code.rawValue): \(e.message)"))
            }
            return reply
        case .recordStart(let req):
            return await run(timeout: 5) {
                try await Recorder.shared.start(screenshots: req.screenshots ?? false)
                return .actResult(ActResult(ok: true))
            }
        case .recordStop(let req):
            return await run(timeout: 10) {
                .recording(Recording(steps: await Recorder.shared.stop(discard: req.discard ?? false)))
            }
        case .getScreenshot(let req):
            return await run(timeout: 10) {
                .screenshot(try await ScreenCapture.capture(target: req.target, scale: req.scale))
            }
        case .getScreenText(let req):
            return await run(timeout: 40) {          // the first read may still be loading the recognizer
                .screenText(try await ScreenCapture.text(target: req.target, keepImage: req.keepImage ?? false))
            }
        case .getScreenContext(let req):
            return await run(timeout: 5) {
                guard AXIsProcessTrusted() else { throw AXTree.Failure.notTrusted }
                if req.focusBody == true, let front = NSWorkspace.shared.frontmostApplication {
                    _ = ScreenContext.focusBody(pid: front.processIdentifier)
                    usleep(250_000)
                }
                guard let c = ScreenContext.read(maxChars: req.maxChars ?? 6000) else { throw AXTree.Failure.appNotFound }
                return .screenContext(ScreenContextInfo(app: c.app, bundleId: c.bundleID, window: c.window, field: c.field,
                                                        fieldIsText: c.fieldIsText, fieldSingleLine: c.fieldIsSingleLine,
                                                        text: c.text))
            }
        default:
            return .error(ErrorPayload(code: .invalidArgs, message: "\(message.type) isn't a control request"))
        }
    }

    /// Runs `work` off the main actor (AX calls block) and gives up after `timeout` seconds.
    private static func run(timeout: Double, _ work: @escaping @Sendable () async throws -> Message) async -> Message {
        await withTaskGroup(of: Message.self) { group in
            group.addTask {
                do {
                    return try await Task.detached(priority: .userInitiated) { try await work() }.value
                } catch let f as Actions.Failure {
                    return .error(ErrorPayload(code: f.code, message: f.message))
                } catch AXTree.Failure.notTrusted {
                    return .error(ErrorPayload(code: .permissionDenied, message: "Accessibility isn't allowed for Autm"))
                } catch AXTree.Failure.appNotFound {
                    return .error(ErrorPayload(code: .appNotFound, message: "that app isn't running"))
                } catch {
                    return .error(ErrorPayload(code: .invalidArgs, message: String(describing: error)))
                }
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(timeout))
                return .error(ErrorPayload(code: .timeout, message: "took longer than \(Int(timeout)) s"))
            }
            let first = await group.next()!
            group.cancelAll()
            return first
        }
    }
}
