import SwiftUI
import Observation

@Observable
final class NotchState {
    var hovering = false
    var pinned = false                                   // timed "peek" from TaskFeed
    /// False until onboarding is finished: the notch stays hidden and inert.
    var revealed = false
    /// Open while hovered, peeking, talking to it, waiting for your approval, or showing a widget.
    var expanded: Bool {
        // hovering the volume / brightness bar keeps it a bar instead of opening the notch
        revealed && ((hovering && level == nil) || pinned || isVoiceActive || hasPrompt || hubPinned || hubShown || editingHome || fileDrag || choosingFormat)
    }
    var pendingConfirm: ConfirmRequest?
    var pendingAsk: AskRequest?
    var hasPrompt: Bool { pendingConfirm != nil || pendingAsk != nil }
    /// Approve / Deny or a question: taller when the prompt takes two lines or the answers two rows.
    var promptSize: CGSize {
        var h = Theme.confirmSize.height
        if let c = pendingConfirm, c.prompt.count > 38 { h += 24 }
        if let c = pendingConfirm, c.previewLines > 0 { h += CGFloat(c.previewLines) * 18 + 30 }
        if let a = pendingAsk {
            if a.question.count > 40 { h += 20 }
            let chips = Array(a.suggestions.prefix(AskView.maxSuggestions)) + ["Cancel"]
            h += CGFloat(ChipFlow.rows(chips, width: Theme.confirmSize.width - 40) - 1) * 34
        }
        return CGSize(width: Theme.confirmSize.width, height: h)
    }
    var expandedSize: CGSize {
        hasPrompt ? promptSize : showsHub ? CGSize(width: Theme.hubSize.width, height: hubHeight)
            : stepRows > 0 ? CGSize(width: Theme.stepsWidth, height: Theme.expandedSize.height + CGFloat(stepRows) * Theme.stepRow + 14)
            : Theme.expandedSize
    }
    /// Rows of Autopilot's checklist under the agent row (the last few steps).
    var stepRows: Int {
        guard !isVoiceActive, !learning, let steps = task?.steps else { return 0 }
        return min(steps.count, Theme.maxStepRows)
    }
    /// The hub's own height: the floating capsule sits below it, so the widget keeps the bar's room.
    var hubHeight: CGFloat {
        if tab == .home && !editingHome && Appearance.shared.tabBar == .floating { return Theme.homeHeight }
        return Theme.hubSize.height - (Appearance.shared.tabBar == .floating ? 6 : 0)
    }
    /// The floating tab capsule shows under the open hub.
    var showsCapsule: Bool { expanded && showsHub && Appearance.shared.tabBar == .floating && !capsuleHidden }
    /// The teleprompter reading: everything goes to the script, no tabs.
    var capsuleHidden = false

    // hub (widgets)
    var tab: WidgetID = .home
    /// Something from another app is being dragged over the notch: the Shelf shows its drop zones
    /// (and the notch stays open) until the mouse is let go.
    var fileDrag = false
    /// Just dropped something: the notch closes and stays closed under the pointer until it leaves.
    var hoverSuppressed = false

    /// A drop landed on the Shelf's zones: close up and let the closed notch show how it goes.
    func closeAfterDrop() {
        fileDrag = false
        hubShown = false
        hoverSuppressed = true
        hovering = false
    }
    /// Files dropped on Convert: the notch stays open on the format picker until you pick or close it.
    var choosingFormat = false
    /// Editing Home's cards (stays open until ✕ or ✓).
    var editingHome = false
    /// Pin button in the hub header: stays open until unpinned.
    var hubPinned = false
    /// Clef opened a widget ("what's the weather"); closes on its own.
    var hubShown = false
    /// Recent requests and how they ended, newest first (Ask Autm tab).
    var history: [TaskRecord] = []
    /// Widgets when idle; the agent row while something is happening. A widget Clef opened stays
    /// up while its task finishes, with the answer on top.
    var showsHub: Bool {
        // a finished task's notice doesn't hold the hub back: hovering after it opens the widgets
        !hasPrompt && !isVoiceActive && !learning && (task == nil || hubShown || !isWorking)
    }
    /// Listening for a spoken reply to the prompt (no wake word, no key).
    var replyListening = false
    /// Requests waiting behind the running one, oldest first.
    var queued: [String] = []
    /// "Learn this": the recorder is watching you (red dot, "Learning…").
    var learning = false
    var collapsedSize = CGSize(width: 272, height: 32)   // set from the real notch at launch

    /// Volume or brightness just changed (the media keys): the closed notch widens to show it.
    struct LevelHUD: Equatable {
        enum Kind { case volume, brightness }
        var kind: Kind
        var value: Double                                  // 0...1
        var muted = false
        var micMuted: Bool?                                // nil: the mic can't be muted
    }
    var level: LevelHUD?
    static let hudExtra: CGFloat = 40          // wider on each side
    static let hudRow: CGFloat = 38            // and a row taller, for the bar and its buttons
    /// The closed notch's size right now: a little bigger while the volume / brightness bar shows.
    var restingSize: CGSize {
        if level != nil {
            return CGSize(width: collapsedSize.width + 2 * Self.hudExtra, height: collapsedSize.height + Self.hudRow)
        }
        if showsBanner {                                   // a two-line moment: VPN, a drive, the battery
            return CGSize(width: max(collapsedSize.width + 150, 420), height: bannerTop + Self.bannerRow)
        }
        return collapsedSize
    }
    static let bannerRow: CGFloat = 58
    /// A banner shows in the closed notch (never over the volume bar or the open notch).
    var showsBanner: Bool { ActivityCenter.shared.banner != nil && level == nil && !expanded && revealed }
    /// Where a banner's row starts: under the hardware notch, or at the island's top.
    var bannerTop: CGFloat { floating ? 0 : collapsedSize.height }
    var hasHardwareNotch = false
    /// A free-standing island below the menu bar (Settings › Appearance) instead of the notch itself.
    var floating = false
    /// How far below the screen's top edge the notch starts (the menu bar and a gap, when floating).
    var topInset: CGFloat = 0

    /// Before the reveal: exactly the hardware notch (invisible), or the pill itself on
    /// screens without one (it's slid up out of view instead).
    var hiddenSize: CGSize {
        hasHardwareNotch && !floating
            ? CGSize(width: collapsedSize.width - 2 * Theme.wing, height: collapsedSize.height)
            : collapsedSize
    }
    var task: AgentTask?
    var backendConnected = false                         // false -> mascot sleeps
    var blobOverride: BlobState?                         // set by `ui_state`
    var speaking = false                                  // Autm's own voice is talking (the orb pulses)
    var statusLabel: String?                             // `ui_state.label`, shown when there's no task

    // voice (push-to-talk)
    var voice: VoiceState = .off {
        didSet { if voice == .listening, oldValue != .listening { onListening?() } }
    }
    /// You started talking (stops Clef mid-sentence).
    @ObservationIgnored var onListening: (() -> Void)?
    var transcript = ""                                  // live while listening
    var micLevel: Double = 0                             // 0...1, drives the level meter
    var hint: String?                                    // one-line fix-it, e.g. mic not allowed
    var wakeArmed = false                                // "Hey Autm" is being listened for
    var listeningByWake = false                          // current utterance started by the wake word

    var isWorking: Bool {
        if case .working = task?.phase { return true }
        return false
    }

    var isVoiceActive: Bool { (voice == .listening || voice == .processing) && (!dictating || dictationInNotch) }
    /// Dictation mode is listening; the notch shows it only when its indicator style is "Notch".
    var dictating = false
    var dictationInNotch = false

    /// Mascot expression: listening wins, then asleep without a backend, then an explicit
    /// `ui_state`, then the task phase.
    var blob: BlobState {
        if voice == .listening { return .listening }
        if speaking { return .speaking }
        if !backendConnected { return .sleep }
        if let blobOverride { return blobOverride }
        switch task?.phase {
        case nil: return .idle
        case .working: return .thinking
        case .done: return .done
        case .failed: return .alert
        }
    }

    static let idleVerbs = [
        "Chilling on the beach", "Sipping a coconut", "Napping in a hammock",
        "Watching the waves", "Building sandcastles", "Catching some sun",
        "Surfing the idle", "Counting seashells",
    ]

    /// Big line: what's happening right now. Idle phrases rotate every `period` seconds.
    func headline(at date: Date, period: TimeInterval = 6) -> String {
        if isVoiceActive && dictating { return transcript.isEmpty ? "Dictating…" : transcript }
        if isVoiceActive { return transcript.isEmpty ? "Listening…" : transcript }
        switch task?.phase {
        case .working: return task?.activity ?? "Thinking"
        case .done(let summary): return summary ?? "Done"
        case .failed(let message): return message ?? "Failed"
        case nil:
            if let hint { return hint }
            if let statusLabel { return statusLabel }
            let i = Int(date.timeIntervalSinceReferenceDate / period) % Self.idleVerbs.count
            return Self.idleVerbs[i]
        }
    }

    var failed: Bool {
        if case .failed = task?.phase { return true }
        return false
    }

    /// Small line under the headline: the task itself, plus the outcome once finished.
    var subtitle: String? {
        switch voice {
        case .listening: return listeningByWake ? "Pause when you're done" : "Release ⌥Space to send"
        case .processing: return "Sending…"
        default: break
        }
        guard let task else { return nil }
        if let next = queued.first, isWorking {
            return queued.count > 1 ? "Up next: \(next) (+\(queued.count - 1))" : "Up next: \(next)"
        }
        switch task.phase {
        case .working: return task.label
        case .done: return "Done · \(task.label)"
        case .failed: return "Failed · \(task.label)"
        }
    }
}
