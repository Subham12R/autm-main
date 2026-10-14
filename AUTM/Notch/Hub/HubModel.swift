import AppKit
import Foundation
import Observation

/// Everything the notch hub shows: the widget stores, plus "show this tab" for Clef.
@Observable
final class HubModel {
    let settings: HubSettings
    let todos: TodoStore
    let timers = TimerStore()
    let system = SystemStore()
    let calendar = CalendarStore()
    let music = NowPlayingStore()
    let weather: WeatherStore
    let usage: UsageStore
    let screenTime = ScreenTimeStore()
    let coding = CodingStore()
    let prompter = PrompterStore()
    let clipboard = ClipboardStore()
    let shelf: ShelfStore
    let shelfActions: ShelfActions
    let home = HomeLayout()
    let output = AudioOutputStore()
    let mixer = AppVolumeStore()
    let notices = NoticeCenter.shared
    @ObservationIgnored private lazy var prompterListener = PrompterListener(store: prompter)
    /// The mic is the teleprompter's while it follows your voice (the wake word pauses).
    @ObservationIgnored var onPrompterMic: ((Bool) -> Void)?
    @ObservationIgnored private var pinnedBeforePrompter: Bool?
    /// Taught skills (from the backend's settings info) and asking for a fresh list.
    @ObservationIgnored var skills: () -> [SkillInfo] = { [] }
    @ObservationIgnored var refreshSkills: () -> Void = {}

    /// Ask Autm: the conversation (Gemma answers questions; actions run as tasks).
    private(set) var chat: [ChatLine] = []
    @ObservationIgnored private var awaitingTask = false

    /// Shown for ~4 s in the closed notch after the charger is plugged in.
    private(set) var chargingFlash: BatteryInfo?

    @ObservationIgnored private let state: NotchState
    @ObservationIgnored private var hideTask: Task<Void, Never>?
    @ObservationIgnored private var flashTask: Task<Void, Never>?
    /// Send a protocol message to the backend (Ask Autm tab).
    @ObservationIgnored var send: ((Message) -> Void)?
    @ObservationIgnored var openSettings: (() -> Void)?

    init(state: NotchState, settings: HubSettings, todos: TodoStore = TodoStore()) {
        self.state = state
        self.settings = settings
        self.todos = todos
        let shelf = ShelfStore()
        self.shelf = shelf
        shelfActions = ShelfActions(shelf: shelf)
        AirDropSender.shared.actions = shelfActions
        weather = WeatherStore(settings: settings)
        usage = UsageStore(settings: settings)
    }

    /// Live parts that don't wait for a tab: music state, battery, timer chimes.
    func start() {
        music.lyricsEnabled = { [settings] in settings.lyrics }
        music.start()
        system.startBattery()
        screenTime.start()
        system.onPlugIn = { [weak self] b in self?.flashCharging(b) }
        ActivityCenter.shared.start()
        ScreenRecorder.shared.onSaved = { [shelf] url in shelf.addFile(url) }
        prompter.onListening = { [weak self] on in self?.prompterMic(on) }
        clipboard.start()
        notices.start()
        timers.onFinish = { [weak self] t in
            guard let self else { return }
            state.tab = .timers
            show(for: 5)
        }
    }

    /// A tab became visible: load what it needs.
    func activate(_ tab: WidgetID) {
        switch tab {
        case .home:
            music.refresh()
            calendar.reload()
            Task { await weather.refreshIfNeeded() }
        case .music: music.refresh()
        case .weather: Task { await weather.refreshIfNeeded() }
        case .calendar, .reminders, .todos: calendar.reload()
        case .system: system.sample()
        case .usage: Task { await usage.refreshIfNeeded() }
        case .coding: Task { await coding.refresh() }
        case .batteries: system.refreshDevices()
        case .skills: refreshSkills()
        case .mixer: mixer.refresh()
        case .ask, .timers, .screentime, .prompter, .shelf, .mirror, .grid, .clipboard: break
        case .notices: notices.recheckHistory()
        }
    }

    var canSendTasks: Bool { send != nil && state.backendConnected }

    /// Ask Autm: send a message; `chat_reply` comes back through `received(_:)`.
    func ask(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, canSendTasks else { return }
        let history = chat.suffix(6).filter { !$0.pending }.map { ChatTurn(role: $0.fromUser ? "user" : "autm", text: $0.text) }
        chat.append(ChatLine(text: text, fromUser: true))
        chat.append(ChatLine(text: "Thinking", fromUser: false, pending: true))
        send?(.chat(Chat(text: text, history: history.isEmpty ? nil : Array(history))))
    }

    func received(_ reply: ChatReply) {
        if let i = chat.lastIndex(where: \.pending) { chat.remove(at: i) }
        chat.append(ChatLine(text: reply.text, fromUser: false, pending: reply.task))
        awaitingTask = reply.task
        if chat.count > 40 { chat.removeFirst(chat.count - 40) }
    }

    /// A task finished; if Ask Autm started it, its summary is the answer.
    func taskFinished(summary: String?, ok: Bool) {
        guard awaitingTask else { return }
        awaitingTask = false
        if let i = chat.lastIndex(where: \.pending) { chat.remove(at: i) }
        chat.append(ChatLine(text: summary ?? (ok ? "Done" : "That didn't work"), fromUser: false, failed: !ok))
    }

    func clearChat() { chat.removeAll(); awaitingTask = false }

    // MARK: Clef: show a widget and answer

    /// Open the hub on `tab` for `seconds` (longer while you hover), loading fresh data, and
    /// return a one-line answer for Clef to show and say.
    func present(_ tab: WidgetID, seconds: TimeInterval = 8) async -> String {
        state.tab = tab.tab
        show(for: seconds)
        switch tab {
        case .weather:
            await weather.refreshIfNeeded()
            return weather.summary
        case .calendar:
            if calendar.eventAccess == .unknown { await calendar.requestEvents() }
            calendar.selectedDay = Calendar.current.startOfDay(for: .now)
            calendar.month = .now
            calendar.reload()
            return calendar.summary
        case .reminders:
            if calendar.reminderAccess == .unknown { await calendar.requestReminders() }
            calendar.reload()
            try? await Task.sleep(for: .milliseconds(300))      // reminders load asynchronously
            return calendar.remindersSummary
        case .music:
            music.refresh()
            try? await Task.sleep(for: .milliseconds(400))
            return music.summary
        case .system:
            system.sample()
            try? await Task.sleep(for: .seconds(1))
            system.sample()                                      // CPU needs two samples
            return system.summary
        case .prompter: return prompter.summary
        case .skills:
            refreshSkills()
            let n = skills().count
            return n == 0 ? "No skills yet. Press record to teach one" : "\(n) skill\(n == 1 ? "" : "s") you taught me"
        case .todos: return todos.summary
        case .timers: return timers.summary
        case .shelf:
            let n = shelf.items.count
            return n == 0 ? "The shelf is empty. Drop anything on the notch to keep it there" : "\(n) thing\(n == 1 ? "" : "s") on your shelf"
        case .mirror: return "Here's your camera"
        case .notices: return notices.summary
        case .usage:
            await usage.refresh()
            return usage.summary
        case .screentime:
            return screenTime.summary
        case .coding:
            await coding.refresh()
            return coding.summary
        case .batteries:
            system.refreshDevices()
            try? await Task.sleep(for: .milliseconds(600))
            return batterySummary
        case .home, .ask, .grid, .clipboard, .mixer:
            activate(tab)
            return "Here you go"
        }
    }

    /// `widget` from the backend: show a tab, or change something in it, and answer in one line.
    func handle(_ w: Widget) async -> WidgetResult {
        if w.widget == .volume || w.widget == .brightness {         // Autm's own control, its bar in the notch
            guard let keys = MediaKeys.current, MediaKeys.enabled else {
                return WidgetResult(ok: false, summary: "Volume and brightness in the notch are off")
            }
            let r = keys.command(w.widget == .volume ? .volume : .brightness, w.value ?? "")
            return WidgetResult(ok: r.ok, summary: r.summary)
        }
        if w.widget == .clipboard {                               // no tab: answered in words
            if w.action == .set {
                guard let item = clipboard.restore(Int(w.seconds ?? 2)) else { return WidgetResult(ok: false, summary: "I don't have that many copies") }
                return WidgetResult(ok: true, summary: "Copied “\(item.text.prefix(50))” again")
            }
            return WidgetResult(ok: true, summary: clipboard.summary(Int(w.seconds ?? 3)))
        }
        if w.action == .show, tab(w) == .calendar, w.value == "free" {    // "when am I free tomorrow"
            if calendar.eventAccess == .unknown { await calendar.requestEvents() }
            let day = w.at.map { Date(timeIntervalSince1970: $0) } ?? .now
            state.tab = .calendar
            show(for: 8)
            return WidgetResult(ok: true, summary: calendar.freeTime(on: day, minutes: w.minutes ?? 30))
        }
        if w.action == .show, w.widget == .music, w.value == "lyrics" {
            settings.lyrics = true
        }
        guard let tab = WidgetID(rawValue: w.widget.rawValue) else {
            return WidgetResult(ok: false, summary: "I don't have that widget")
        }
        if w.action == .show, tab == .calendar, let at = w.at {      // "what do I have on friday"
            if calendar.eventAccess == .unknown { await calendar.requestEvents() }
            state.tab = .calendar
            show(for: 8)
            return WidgetResult(ok: true, summary: calendar.show(day: Date(timeIntervalSince1970: at)))
        }
        if w.action == .show {
            return WidgetResult(ok: true, summary: await present(tab))
        }
        let (ok, summary) = await perform(w, on: tab)
        return WidgetResult(ok: ok, summary: summary)
    }

    private func tab(_ w: Widget) -> WidgetID? { WidgetID(rawValue: w.widget.rawValue) }

    private static func json(_ rows: [[String: String]]) -> String {
        (try? JSONSerialization.data(withJSONObject: rows)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
    }

    /// Clef: change something in a widget ("add milk to my to-dos", "set a 5 minute timer").
    func perform(_ w: Widget, on tab: WidgetID) async -> (ok: Bool, summary: String) {
        let text = w.text?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let seconds = w.seconds
        switch (tab, w.action) {
        case (.calendar, .add):
            guard !text.isEmpty, let at = w.at else { return (false, "What should I put on your calendar, and when?") }
            if calendar.eventAccess == .unknown { await calendar.requestEvents() }
            let start = Date(timeIntervalSince1970: at)
            let allDay = w.allDay ?? false
            guard calendar.addEvent(text, start: start, minutes: w.minutes ?? 60, allDay: allDay) else {
                return (false, calendar.eventAccess == .granted ? "I couldn't add that event"
                        : "I need access to your calendar first")
            }
            _ = await present(.calendar, seconds: 6)
            let day = Calendar.current.isDateInToday(start) ? "today"
                : Calendar.current.isDateInTomorrow(start) ? "tomorrow" : start.formatted(.dateTime.weekday(.wide).month().day())
            let time = allDay ? "" : " at \(start.formatted(date: .omitted, time: .shortened))"
            return (true, "Added “\(text)” \(day)\(time)")
        case (.todos, .add):
            guard let item = todos.add(text) else { return (false, "What should the to-do say?") }
            _ = await present(.todos, seconds: 5)
            return (true, "Added “\(item.text)” to your to-dos")
        case (.todos, .star):
            guard let item = todos.star(matching: text) else { return (false, "I couldn't find that to-do") }
            _ = await present(.todos, seconds: 5)
            return (true, "Starred “\(item.text)”")
        case (.todos, .remove):
            guard let item = todos.remove(matching: text) else { return (false, "I couldn't find that to-do") }
            _ = await present(.todos, seconds: 5)
            return (true, "Removed “\(item.text)”")
        case (.calendar, .move):
            guard !text.isEmpty, let at = w.at else { return (false, "Which event, and when to?") }
            if calendar.eventAccess == .unknown { await calendar.requestEvents() }
            let start = Date(timeIntervalSince1970: at)
            guard let title = calendar.moveEvent(matching: text, to: start) else {
                return (false, calendar.eventAccess == .granted ? "I couldn't find “\(text)” in the next four weeks"
                        : "I need access to your calendar first")
            }
            state.tab = .calendar
            show(for: 6)
            return (true, "Moved “\(title)” to \(start.formatted(.dateTime.weekday(.wide).hour().minute()))")
        case (.calendar, .remove):
            if calendar.eventAccess == .unknown { await calendar.requestEvents() }
            guard calendar.eventAccess == .granted else { return (false, "I need access to your calendar first") }
            if w.value == "find" {
                return (true, Self.json(calendar.findEvents(matching: text, on: w.at.map { Date(timeIntervalSince1970: $0) })))
            }
            guard let id = w.value, let title = calendar.deleteEvent(id: id) else { return (false, "I couldn't delete that event") }
            state.tab = .calendar
            show(for: 5)
            return (true, "Deleted “\(title)”")
        case (.reminders, .remove):
            if calendar.reminderAccess == .unknown { await calendar.requestReminders() }
            guard calendar.reminderAccess == .granted else { return (false, "I need access to your reminders first") }
            if w.value == "find" {
                calendar.reload()
                try? await Task.sleep(for: .milliseconds(300))          // reminders load asynchronously
                return (true, Self.json(calendar.findReminders(matching: text)))
            }
            guard let id = w.value, let title = calendar.deleteReminder(id: id) else { return (false, "I couldn't delete that reminder") }
            _ = await present(.reminders, seconds: 5)
            return (true, "Deleted the reminder “\(title)”")
        case (.reminders, .complete):
            if calendar.reminderAccess == .unknown { await calendar.requestReminders() }
            calendar.reload()
            try? await Task.sleep(for: .milliseconds(300))
            guard let r = calendar.completeReminder(matching: text) else { return (false, "I couldn't find that reminder") }
            _ = await present(.reminders, seconds: 5)
            return (true, "Checked off “\(r.title)”")
        case (.prompter, .load):
            guard !text.isEmpty else { return (false, "The script came out empty") }
            prompter.load(text)
            _ = await present(.prompter, seconds: 20)
            return (true, "Your script is ready. Say “start the teleprompter” when you are")
        case (.prompter, .start), (.prompter, .resume):
            guard !prompter.isEmpty else { return (false, "There's no script yet. Ask me to write one") }
            state.tab = .prompter
            prompter.start()
            return (true, prompter.listening ? "Go ahead, I'll follow your voice" : "Rolling at \(Int(prompter.wpm)) words a minute")
        case (.prompter, .pause), (.prompter, .stop):
            prompter.pause()
            return (true, "Paused")
        case (.prompter, .restart):
            prompter.restart()
            return (true, "Back to the top")
        case (.prompter, .speed):
            prompter.speed(w.value)
            return (true, "\(Int(prompter.wpm)) words a minute")
        case (.prompter, .set):
            prompter.followVoice = w.value != "off"
            return (true, prompter.followVoice ? "I'll follow your voice" : "Scrolling at a steady speed")
        case (.todos, .complete):
            guard let item = todos.complete(matching: text) else { return (false, "I couldn't find that to-do") }
            _ = await present(.todos, seconds: 5)
            return (true, "Checked off “\(item.text)”")
        case (.timers, .start) where w.value == "stopwatch":
            timers.startStopwatch()
            _ = await present(.timers, seconds: 4)
            return (true, "Stopwatch running")
        case (.timers, .stop) where w.value == "stopwatch":
            guard let ran = timers.stopStopwatch() else { return (false, "No stopwatch is running") }
            _ = await present(.timers, seconds: 4)
            return (true, "Stopwatch: \(TimerStore.spoken(ran))")
        case (.timers, .start) where w.value == "pomodoro":
            let focus = seconds ?? 25 * 60, rest = (w.minutes ?? 5) * 60
            timers.pomodoro(focus: focus, rest: rest)
            _ = await present(.timers, seconds: 4)
            return (true, "Focus for \(TimerStore.spoken(focus)), then a \(TimerStore.spoken(rest)) break")
        case (.timers, .pause), (.timers, .resume):
            let pausing = w.action == .pause
            if text.isEmpty, timers.timers.isEmpty, timers.stopwatchStart != nil {
                pausing ? timers.pauseStopwatch() : timers.startStopwatch()
                return (true, pausing ? "Stopwatch paused" : "Stopwatch running")
            }
            guard let t = timers.setPaused(pausing, label: text.isEmpty ? nil : text) else {
                return (false, timers.timers.isEmpty ? "No timers are running" : pausing ? "Nothing to pause" : "Nothing is paused")
            }
            _ = await present(.timers, seconds: 4)
            return (true, pausing ? "Paused \(t.label), \(TimerStore.spoken(t.remaining())) left" : "\(t.label) is running again")
        case (.timers, .start):
            guard let seconds, seconds > 0 else { return (false, "How long should the timer be?") }
            let t = timers.start(seconds: seconds, label: text.isEmpty ? nil : text)
            _ = await present(.timers, seconds: 4)
            return (true, "Timer set for \(TimerStore.spoken(t.duration))")
        case (.timers, .stop):
            let n = timers.timers.count
            timers.cancelAll()
            return (true, n == 0 ? "No timers were running" : n == 1 ? "Timer stopped" : "Stopped \(n) timers")
        case (.reminders, .add):
            guard !text.isEmpty else { return (false, "What should I remind you about?") }
            if calendar.reminderAccess == .unknown { await calendar.requestReminders() }
            let due = seconds.map { Date.now.addingTimeInterval($0) }
            guard calendar.addReminder(text, due: due) else { return (false, "I couldn't add that reminder") }
            _ = await present(.reminders, seconds: 5)
            if let due {
                return (true, "I'll remind you to \(text) at \(due.formatted(date: .omitted, time: .shortened))")
            }
            return (true, "Added “\(text)” to your reminders")
        default:
            return (false, "I can't do that in \(tab.title) yet")
        }
    }

    // MARK: skills (teach by showing)

    var learning: Bool { state.learning }

    /// The Record button: same as saying "learn this" / "learn how to <name>".
    func startLearning(name: String) {
        let name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        send?(.userTask(UserTask(text: name.isEmpty ? "learn this" : "learn how to \(name)", source: .text)))
    }

    /// The Done button: same as saying "done".
    func finishLearning() {
        send?(.userTask(UserTask(text: "done", source: .text)))
    }

    func runSkill(_ skill: SkillInfo) {
        guard let trigger = skill.triggers.first(where: { !$0.contains("{") }) ?? skill.triggers.first else { return }
        send?(.userTask(UserTask(text: trigger, source: .text)))
    }

    // MARK: teleprompter

    /// "Write with Autm" in the editor: the same request as saying it, so it goes through the tool.
    func writeScript(about topic: String, minutes: Double) {
        let length = minutes < 1 ? "30 second" : "\(Int(minutes)) minute"
        send?(.userTask(UserTask(text: "write a \(length) teleprompter script about \(topic)", source: .text)))
    }

    /// Running: the hub stays open, no tab bar; the mic follows your voice when asked.
    private func prompterMic(_ on: Bool) {
        if prompter.mode == .running {
            if pinnedBeforePrompter == nil { pinnedBeforePrompter = state.hubPinned }
            state.hubPinned = true
            state.hubShown = true
        } else if let was = pinnedBeforePrompter {
            state.hubPinned = was
            pinnedBeforePrompter = nil
        }
        if on, !prompterListener.isRunning {
            onPrompterMic?(true)
            prompterListener.start()
        } else if !on, prompterListener.isRunning {
            prompterListener.stop()
            onPrompterMic?(false)
        }
    }

    /// "Mac 82%, charging. AirPods Pro: left 90%, right 88%, case 40%."
    var batterySummary: String {
        var parts: [String] = []
        if let b = system.battery { parts.append("Mac \(b.percent)%\(b.charging ? ", charging" : "")") }
        for d in system.devices {
            let levels = d.parts.map { p in p.label.isEmpty ? "\(p.percent)%" : "\(p.label == "L" ? "left" : p.label == "R" ? "right" : p.label.lowercased()) \(p.percent)%" }
            parts.append("\(d.name): " + levels.joined(separator: ", "))
        }
        return parts.isEmpty ? "No batteries to show" : parts.joined(separator: ". ")
    }

    private func show(for seconds: TimeInterval) {
        hideTask?.cancel()
        state.hubShown = true
        hideTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            while self?.state.hovering == true, !Task.isCancelled {        // never close under the pointer
                try? await Task.sleep(for: .milliseconds(200))
            }
            guard !Task.isCancelled else { return }
            self?.state.hubShown = false
        }
    }

    private func flashCharging(_ b: BatteryInfo) {
        guard settings.liveActivities else { return }
        if Appearance.shared.banners {                     // the two-line banner, Droppy style
            let full = b.percent >= 100
            ActivityCenter.shared.show(ActivityBanner(
                symbol: full ? "battery.100percent.bolt" : "bolt.fill", tint: .green,
                title: full ? "Full Battery" : "Charging",
                subtitle: full ? "Your Mac is fully charged" : "Plugged in",
                accessory: .value("\(b.percent)%", tint: .green), seconds: 4))
            return
        }
        flashTask?.cancel()
        chargingFlash = b
        flashTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(4))
            guard !Task.isCancelled else { return }
            self?.chargingFlash = nil
        }
    }
}
