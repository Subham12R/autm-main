#if DEBUG
import SwiftUI

/// UI audit (`-AUTMUIAudit <dir>`, run by scripts/ui_audit.py): drives the notch through every state it can
/// enumerate, on a notched Mac and as the floating island, and renders each to `<dir>/<state>.png` with an
/// offscreen window (no screen capture). Text is set to the longest it gets in real use (long task
/// labels, long answers, many suggestions), because that's where clipping shows. Writes `states.json`
/// listing every state, so the script can check that none went missing.
@MainActor
enum UIAudit {
    static let long = "Find the cheapest flight to Delhi on Friday evening and add the booking to my calendar"
    static let longAnswer = "Moved “Design review with Priya and the platform team” to Thursday at 4:00 PM and told everyone on the invite"

    static func run(to dir: URL) async {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? await BlobView.precompile()
        var names: [String] = []
        let state = NotchState()
        state.revealed = true
        state.backendConnected = true
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("autm-audit-todos.json")
        try? FileManager.default.removeItem(at: scratch)
        let todos = TodoStore(url: scratch)
        let hub = HubModel(state: state, settings: HubSettings(), todos: todos)
        let host = NSHostingView(rootView: NotchView(state: state, hub: hub).background(Color(white: 0.82)))
        host.frame = CGRect(origin: .zero, size: Theme.panelSize)
        let window = NSWindow(contentRect: host.frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = host
        window.setFrameOrigin(NSPoint(x: -10_000, y: -10_000))
        window.orderFrontRegardless()

        func save(_ name: String) async {
            try? await Task.sleep(for: .milliseconds(650))          // let the springs settle
            host.layoutSubtreeIfNeeded()
            guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
            host.cacheDisplay(in: host.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("\(name).png"))
            names.append(name)
        }
        func reset() {
            state.task = nil
            state.voice = .armed
            state.transcript = ""
            state.hint = nil
            state.pendingConfirm = nil
            state.pendingAsk = nil
            state.queued = []
            state.level = nil
            state.pinned = false
            state.hubPinned = false
            state.hubShown = false
            state.learning = false
            state.statusLabel = nil
            ActivityCenter.shared.dismissBanner()
            ActivityCenter.shared.debugSetCall(nil)
            hub.calendar.debugSet(events: [])
            hub.timers.cancelAll()
        }

        for floating in [false, true] {
            state.hasHardwareNotch = !floating
            state.floating = floating
            state.topInset = floating ? 8 : 0
            state.collapsedSize = floating ? CGSize(width: Theme.floatingNotch.width + 2 * Theme.wing, height: Theme.floatingNotch.height)
                : CGSize(width: 185 + 2 * Theme.wing, height: 32)
            let p = floating ? "island" : "notch"
            reset()

            // resting
            state.backendConnected = false
            await save("\(p)-sleeping")
            state.backendConnected = true
            await save("\(p)-idle")
            state.wakeArmed = true
            await save("\(p)-idle-wake-armed")
            state.wakeArmed = false

            // voice
            state.voice = .listening
            state.micLevel = 0.6
            state.transcript = "open the chat"
            await save("\(p)-listening")
            state.transcript = long
            await save("\(p)-listening-long")
            state.listeningByWake = true
            await save("\(p)-listening-wake")
            state.listeningByWake = false
            state.voice = .processing
            await save("\(p)-processing")
            reset()
            state.hint = "Allow the microphone in System Settings › Privacy & Security, then hold ⌥Space again"
            state.pinned = true                                 // a hint peeks the notch open (VoiceController.showHint)
            await save("\(p)-hint-long")
            reset()

            // a task
            state.task = AgentTask(label: "play lo-fi", activity: "Searching Spotify")
            await save("\(p)-working")
            state.task = AgentTask(label: long, activity: "Comparing fares on three airline sites and the travel agent")
            state.pinned = true
            await save("\(p)-working-long-open")
            state.pinned = false
            state.task = AgentTask(label: "move the design review", phase: .done(summary: "Done"))
            await save("\(p)-done")
            state.task = AgentTask(label: "move the design review", phase: .done(summary: longAnswer))
            state.pinned = true
            await save("\(p)-done-long-open")
            state.task = AgentTask(label: long, phase: .failed(message: "Couldn't sign in to the airline's site: the page kept asking for a one-time code"))
            await save("\(p)-failed-long-open")
            state.pinned = false
            state.queued = ["play lo-fi", "what's the weather", "remind me to call mom at 7"]
            state.task = AgentTask(label: "archive the newsletter", activity: "Archiving")
            await save("\(p)-working-queued")
            reset()

            // Autopilot's checklist, longest it gets
            var pilot = AgentTask(label: "order a usb c hub on amazon", activity: "Add to Cart")
            pilot.steps = [TaskStep(text: "Opened amazon.in search for “usb c hub with ethernet and 100 W passthrough”", state: .done),
                           TaskStep(text: "Skipped the sponsored results", state: .done),
                           TaskStep(text: "Couldn't open the first result: it was out of stock", state: .failed),
                           TaskStep(text: "Opened Anker 7-in-1 USB-C Hub", state: .done),
                           TaskStep(text: "Add to Cart", state: .active),
                           TaskStep(text: "Check out", state: .pending)]
            state.task = pilot
            state.pinned = true
            await save("\(p)-autopilot")
            reset()

            // approvals and questions
            state.task = AgentTask(label: "email the report to Priya", activity: "Sending")
            state.pendingConfirm = ConfirmRequest(prompt: "Send this email?", detail: "To Priya Sharma · “Q3 report”", risk: .write) { _ in }
            await save("\(p)-confirm")
            state.pendingConfirm = ConfirmRequest(prompt: "Delete 214 files from Downloads? This can't be undone",
                                                  detail: "rm -rf ~/Downloads/old-builds ~/Downloads/screen-recordings-2025 ~/Downloads/*.dmg",
                                                  risk: .terminal) { _ in }
            await save("\(p)-confirm-long-terminal")
            state.pendingConfirm = nil
            state.pendingAsk = AskRequest(question: "Which playlist?", suggestions: ["Lo-fi beats", "Focus", "Chill"]) { _, _ in }
            await save("\(p)-ask")
            state.pendingAsk = AskRequest(question: "There are several chats called Priya. Which one did you mean?",
                                          suggestions: ["Priya Sharma (work)", "Priya Di", "Priya from the design team",
                                                        "Priya Sharma (old number)", "Priya + Rahul group"]) { _, _ in }
            await save("\(p)-ask-long")
            reset()

            // on a meeting, and one about to start
            ActivityCenter.shared.debugSetCall(("Zoom", Date.now.addingTimeInterval(-754)))
            await save("\(p)-on-meeting")
            reset()
            hub.calendar.debugSet(events: [CalEvent(id: "a", title: "Design review with Priya", start: .now.addingTimeInterval(4 * 60),
                                                    end: .now.addingTimeInterval(64 * 60), allDay: false, color: .blue)])
            await save("\(p)-meeting-soon")
            reset()

            // the volume / brightness HUD, a timer, the learning glow state
            state.level = .init(kind: .volume, value: 0.69, micMuted: false)
            await save("\(p)-volume")
            state.level = NotchState.LevelHUD(kind: .volume, value: 0, muted: true, micMuted: true)
            await save("\(p)-volume-muted")
            state.level = .init(kind: .brightness, value: 0.31)
            await save("\(p)-brightness")
            reset()
            hub.timers.start(seconds: 3 * 3600 + 25 * 60, label: "Long")
            await save("\(p)-timer")
            reset()
            state.learning = true
            state.statusLabel = "Watching how you do it"
            await save("\(p)-learning")
            reset()
        }

        // the open hub, every tab, empty and with data
        state.floating = false
        state.hasHardwareNotch = true
        state.topInset = 0
        state.collapsedSize = CGSize(width: 185 + 2 * Theme.wing, height: 32)
        state.hubPinned = true
        for tab in WidgetID.tabs {
            state.tab = tab
            hub.activate(tab)
            await save("hub-\(tab.rawValue)-empty")
        }
        todos.add("Update landing page")
        if let t = todos.add("Reply to Nikhil about the invoice for September and the two missing receipts") { todos.toggleStar(t.id) }
        if let t = todos.add("Setup Resend") { todos.toggleDone(t.id) }
        hub.timers.start(seconds: 25 * 60, label: "Focus")
        hub.timers.start(seconds: 5 * 60)
        hub.received(ChatReply(text: longAnswer, task: false))
        for tab in [WidgetID.todos, .timers, .ask] {
            state.tab = tab
            hub.activate(tab)
            try? await Task.sleep(for: .milliseconds(600))         // the tab cross-fade, on top of the springs
            await save("hub-\(tab.rawValue)-full")
        }
        state.tab = .shelf
        hub.activate(.shelf)
        state.fileDrag = true
        await save("hub-shelf-drop")
        state.fileDrag = false

        // Autm's own cursor: clicking and typing, in every orb palette
        for (kind, label) in [(AgentCursor.Kind.click, "click"), (.type, "type")] {
            let row = HStack(spacing: 18) {
                ForEach(AgentStyle.all) { st in
                    AgentCursorView(model: Self.cursorModel(kind), palette: st.name)
                }
            }.padding(16).background(Color(white: 0.82))
            let host2 = NSHostingView(rootView: row)
            host2.frame = CGRect(x: 0, y: 0, width: 90 * AgentStyle.all.count + 32, height: 100)
            window.setContentSize(host2.frame.size)
            window.contentView = host2
            try? await Task.sleep(for: .milliseconds(500))
            host2.layoutSubtreeIfNeeded()
            if let rep = host2.bitmapImageRepForCachingDisplay(in: host2.bounds) {
                host2.cacheDisplay(in: host2.bounds, to: rep)
                try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("cursor-\(label).png"))
                names.append("cursor-\(label)")
            }
        }
        window.contentView = host
        window.setContentSize(Theme.panelSize)

        // Settings: before the backend answers (loading), and with everything filled in
        let settings = SettingsModel()
        names += SettingsSnapshot.render(model: settings, voice: VoiceSettings(), hub: HubSettings(), to: dir, prefix: "settings-loading")
        settings.info = sampleSettings()
        names += SettingsSnapshot.render(model: settings, voice: VoiceSettings(), hub: HubSettings(), to: dir, prefix: "settings")

        let manifest = try? JSONSerialization.data(withJSONObject: ["states": names], options: [.prettyPrinted])
        try? manifest?.write(to: dir.appendingPathComponent("states.json"))
        NSApp.terminate(nil)
    }

    static func cursorModel(_ kind: AgentCursor.Kind) -> CursorModel {
        let m = CursorModel()
        m.kind = kind
        return m
    }

    /// Settings as the backend sends them, with long names and every list filled.
    static func sampleSettings() -> SettingsInfo? {
        let json: [String: Any] = [
            "skills": [["name": "Send the weekly report to the whole platform team", "description": "Email the weekly report",
                        "triggers": ["send the weekly report to {person}", "weekly report"]],
                       ["name": "Deep focus", "description": "Do Not Disturb, close Slack, 50 minute timer", "triggers": ["deep focus"]]],
            "models": [["name": "Clef", "repo": "mlx-community/clef-flash-4bit", "size_bytes": 5_412_000_000, "loaded": true],
                       ["name": "Encoder", "repo": "mlx-community/all-MiniLM-L6-v2-4bit", "size_bytes": 21_300_000, "loaded": true],
                       ["name": "Gemma", "repo": "mlx-community/gemma-4-e2b-it-4bit", "size_bytes": 0, "loaded": false]],
            "decision_log": true, "decision_count": 414, "data_dir": "~/Library/Application Support/Autm",
            "autopilot": true, "autopilot_driver": "autm", "browser_tool": true, "browser_cdp": false,
            "memory_on": true,
            "connectors": [["slug": "gmail", "name": "Gmail", "status": "connected", "detail": "Read, answer, sort and send email"],
                           ["slug": "outlook", "name": "Outlook", "status": "off", "detail": "Read and send email"],
                           ["slug": "slack", "name": "Slack", "status": "connecting", "detail": "Read channels and send messages"],
                           ["slug": "apple_mail", "name": "Apple Mail", "status": "on_mac", "detail": "Read and send with the accounts in Mail"],
                           ["slug": "discord", "name": "Discord", "status": "on_screen", "detail": "Works through the Discord app on screen"]],
            "memory": [["id": "1", "kind": "reflection", "task": "add a one piece manga in my cart on amazon",
                        "summary": "don't use notch.add_todo; try another way", "tool": "notch.add_todo"],
                       ["id": "2", "kind": "shortcut", "task": "start my focus timer", "summary": "worked 3 times via notch.start_timer"],
                       ["id": "3", "kind": "outcome", "task": "show my calendar", "ok": true, "count": 7, "tool": "notch.show_calendar"],
                       ["id": "4", "kind": "outcome", "task": "attach to the build session", "ok": false, "tool": "terminal.attach"]],
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: json) else { return nil }
        return try? JSONDecoder().decode(SettingsInfo.self, from: data)
    }
}
#endif
