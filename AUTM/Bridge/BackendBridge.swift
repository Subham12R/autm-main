import Carbon.HIToolbox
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
    private let stopKey = Hotkey()
    private let stopAllKey = Hotkey()
    /// Fired when a prompt appears / goes away, so voice can listen for the answer.
    var onPrompt: (() -> Void)?
    var onPromptClosed: (() -> Void)?
    /// `settings_info` for the Settings window.
    var onSettingsInfo: ((SettingsInfo) -> Void)?
    /// Connected (or reconnected) to the backend: send it what it needs to know (model choices...).
    var onConnected: (() -> Void)?
    private var waiting: [String: CheckedContinuation<Message?, Never>] = [:]

    /// Send and wait for the backend's reply (nil on timeout or when not connected).
    func request(_ message: Message, timeout: Double = 30) async -> Message? {
        guard state.backendConnected else { return nil }
        let id = UUID().uuidString
        return await withCheckedContinuation { (c: CheckedContinuation<Message?, Never>) in
            waiting[id] = c
            client.send(message, id: id)
            DispatchQueue.main.asyncAfter(deadline: .now() + timeout) { [weak self] in
                self?.waiting.removeValue(forKey: id)?.resume(returning: nil)
            }
        }
    }
    /// `widget`: Clef opens (or changes) a notch widget; the answer goes back as `widget_result`.
    var onWidget: ((Widget) async -> WidgetResult)?
    /// `chat_reply`: Ask Autm's answer.
    var onChatReply: ((ChatReply) -> Void)?
    /// `speak`: read a short answer aloud.
    var onSpeak: ((String) -> Void)?
    /// A task finished (ok, summary): the speaker says it in "Everything" mode.
    var onFinished: ((Bool, String?) -> Void)?
    /// A question or approval is showing: its words, for saying it out loud.
    var onPromptText: ((String) -> Void)?
    /// The request running now was spoken (push-to-talk, wake word), not typed.
    private(set) var lastTaskByVoice = false
    /// Counts requests sent, so a delayed "On it" knows whether it's still the same one.
    private(set) var taskSerial = 0
    /// A spoken request was just sent.
    var onVoiceTask: (() -> Void)?
    /// After ⌥Esc, refuse desktop actions until you give a new task (spec 11).
    private var stopped = false

    init(feed: TaskFeed, state: NotchState, permissions: PermissionCenter) {
        self.feed = feed
        self.state = state
        self.permissions = permissions
    }

    func start() {
        client.onMessage = { [weak self] env in self?.route(env) }
        client.onDisconnect = { [weak self] in self?.state.backendConnected = false }
        client.permissions = { [permissions] in permissions.snapshot }
        permissions.observe { [weak self] snapshot in
            guard let self, self.state.backendConnected else { return }   // hello carries it otherwise
            self.client.send(.permissionStatus(snapshot))
        }
        stopKey.onDown = { [weak self] in self?.stopTask() }
        HotkeySettings.shared.bind(stopKey, to: .stop)
        stopAllKey.onDown = { [weak self] in self?.stopTask(all: true) }
        HotkeySettings.shared.bind(stopAllKey, to: .stopAll)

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

    func send(_ message: Message) {
        if case .userTask(let t) = message {               // a new request lifts the stop
            stopped = false
            lastTaskByVoice = t.source == .voice
            taskSerial += 1
        }
        client.send(message)
        if case .userTask(let t) = message, t.source == .voice { onVoiceTask?() }
    }

    /// ⌥Esc (or "stop"): stop now, even if Python is stuck. Deny any pending prompt, tell Python
    /// to cancel, and refuse further actions until the next task. ⌥⇧Esc also clears the queue.
    func stopTask(all: Bool = false) {
        log.info("stop requested (all: \(all))")
        FileLog.write("bridge", "stop requested (all: \(all))")
        state.pendingConfirm?.resolve(false)
        state.pendingAsk?.resolve("", .text)
        if !state.learning { stopped = true }
        if all { state.queued.removeAll() }
        client.send(.cancelTask(CancelTask(all: all ? true : nil)))
        // while learning, ⌥Esc means "done": Python finishes the recording and reports
        if state.isWorking && !state.learning { feed.finished(ok: false, summary: all ? "Stopped everything" : "Stopped") }
    }

    /// Show Approve / Deny in the notch; `completion` runs exactly once.
    private func ask(_ prompt: String, detail: String?, risk: ConfirmRisk, completion: @escaping (Bool) -> Void) {
        state.pendingConfirm?.resolve(false)              // only one question at a time
        var answered = false
        let request = ConfirmRequest(prompt: prompt, detail: detail, risk: risk) { [weak self] approved in
            guard !answered else { return }
            answered = true
            self?.state.pendingConfirm = nil
            self?.onPromptClosed?()
            self?.log.info("confirm \(prompt, privacy: .public): \(approved ? "approved" : "denied", privacy: .public)")
            FileLog.write("bridge", "confirm \(prompt): \(approved ? "approved" : "denied")")
            completion(approved)
        }
        state.pendingConfirm = request
        onPromptText?(prompt)
        onPrompt?()
        // unanswered approvals expire as "no", like the backend assumes; a late tap can't act on a stale step
        DispatchQueue.main.asyncAfter(deadline: .now() + 120) { request.resolve(false) }
    }

    /// Show a question; `completion` runs exactly once with the answer ("" = cancelled).
    private func ask(_ question: String, suggestions: [String], completion: @escaping (String, TaskSource) -> Void) {
        state.pendingAsk?.resolve("", .text)
        var answered = false
        let request = AskRequest(question: question, suggestions: suggestions) { [weak self] text, source in
            guard !answered else { return }
            answered = true
            self?.state.pendingAsk = nil
            self?.onPromptClosed?()
            completion(text, source)
        }
        state.pendingAsk = request
        onPromptText?(question)
        onPrompt?()
    }

    private func perform(_ message: Message, replyTo id: String) {
        Task {
            let reply = await ControlService.reply(to: message)
            if case .error(let e) = reply {
                log.warning("\(message.type, privacy: .public) failed: \(e.code.rawValue, privacy: .public) \(e.message, privacy: .public)")
                FileLog.write("bridge", "\(message.type) failed: \(e.code.rawValue) \(e.message)")
            }
            client.send(reply, replyTo: id)
        }
    }

    private func route(_ env: Envelope) {
        if let r = env.replyTo, let c = waiting.removeValue(forKey: r) {   // an answer to request(_:)
            c.resume(returning: env.message)
            return
        }
        switch env.message {
        case .helloAck(let ack):
            log.info("connected to backend \(ack.backendVersion, privacy: .public)")
            FileLog.write("bridge", "connected to backend \(ack.backendVersion)")
            state.backendConnected = true
            onConnected?()

        case .uiState(let ui):
            let ms = (Date().timeIntervalSince1970 - env.ts) * 1000
            log.info("ui_state \(ui.state.rawValue, privacy: .public) latency \(ms, format: .fixed(precision: 1))ms")
            feed.show(ui.state, label: ui.label, expand: ui.expand ?? false)

        case .taskStarted(let t):
            if let i = state.queued.firstIndex(of: t.label) { state.queued.remove(at: i) }
            feed.started(label: t.label, bundleID: t.app?.bundleId, activity: t.activity)
        case .taskQueued(let q):
            state.queued.append(q.label)
            feed.peek(1.5)
        case .taskProgress(let p):
            feed.progress(activity: p.activity, bundleID: p.app?.bundleId)
        case .taskSteps(let s):
            feed.steps(s.steps)
        case .taskFinished(let f):
            state.pendingConfirm?.resolve(false)
            state.pendingAsk?.resolve("", .text)
            if !(stopped && !state.isWorking) {
                feed.finished(ok: f.ok, summary: f.summary)
                onFinished?(f.ok, f.summary)
            }

        case .ask(let a):
            ask(a.question, suggestions: a.suggestions ?? []) { [client] text, source in
                client.send(.askResult(AskResult(text: text, source: source)), replyTo: env.id)
            }

        case .confirm(let c):
            ask(c.prompt, detail: c.detail, risk: c.risk) { [client] approved in
                client.send(.confirmResult(ConfirmResult(approved: approved)), replyTo: env.id)
            }

        case .act(let act) where stopped:
            log.info("refused \(act.action.rawValue, privacy: .public): stopped by the user")
            client.send(.actResult(ActResult(ok: false, error: "stopped: you pressed ⌥Esc")), replyTo: env.id)

        case .act(let act) where act.requiresConfirm == true:
            let (prompt, detail) = SafetyGate.summary(act)
            ask(prompt, detail: detail, risk: .destructive) { [weak self] approved in
                guard let self else { return }
                if approved {          // the only place an action is ever marked confirmed
                    var args = act.args
                    args["confirmed"] = .bool(true)
                    perform(.act(Act(action: act.action, args: args)), replyTo: env.id)
                } else {
                    client.send(.actResult(ActResult(ok: false, error: "denied: you said no")), replyTo: env.id)
                }
            }

        case .act(let act):
            var args = act.args
            args.removeValue(forKey: "confirmed")          // Python can't approve its own actions
            perform(.act(Act(action: act.action, args: args)), replyTo: env.id)

        case .getTree, .getScreenshot, .getScreenText:
            perform(env.message, replyTo: env.id)

        case .recordStart:
            state.learning = true
            perform(env.message, replyTo: env.id)
        case .recordStop:
            state.learning = false
            perform(env.message, replyTo: env.id)

        case .settingsInfo(let info):
            onSettingsInfo?(info)
        case .providerResult, .transcript, .audioClip, .polished:
            break                                          // a reply that came after request(_:) gave up

        case .widget(let w):
            Task { [client, onWidget] in
                let result = await onWidget?(w) ?? WidgetResult(ok: false, summary: "The notch isn't ready")
                client.send(.widgetResult(result), replyTo: env.id)
            }

        case .chatReply(let r):
            onChatReply?(r)

        case .speak(let s):
            onSpeak?(s.text)
        case .error(let e):
            log.warning("backend error \(e.code.rawValue, privacy: .public): \(e.message, privacy: .public)")
            FileLog.write("bridge", "backend error \(e.code.rawValue): \(e.message)")

        case .hello, .providerConfig, .testProvider, .transcribe, .synthesize, .polish, .userTask, .voiceState, .tree, .screenshot, .actResult, .permissionStatus,
             .confirmResult, .cancelTask, .askResult, .recording, .settingsAction, .widgetResult, .chat, .screenText, .unknown:
            log.warning("unexpected \(env.message.type, privacy: .public) from backend")
        }
    }
}
