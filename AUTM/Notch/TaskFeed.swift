import Foundation

/// Task lifecycle events (mirrors `task_started` / `task_progress` / `task_finished`)
/// plus the peek and clear timing from the spec's lifecycle table.
@MainActor
final class TaskFeed {
    private let state: NotchState
    private var peekTask: Task<Void, Never>?
    private var clearTask: Task<Void, Never>?
    private var overrideTask: Task<Void, Never>?

    /// A task started: the notch must give keyboard focus back before anything is typed.
    var onStarted: (() -> Void)?
    /// A task finished (Ask Autm shows the summary as its answer).
    var onFinished: ((String?, Bool) -> Void)?

    init(state: NotchState) { self.state = state }

    /// `ui_state`: show a mascot state directly. One-shots (wink, happy...) return on their own;
    /// steady states hold until the next `ui_state` or task event.
    func show(_ blob: BlobState, label: String?, expand: Bool) {
        overrideTask?.cancel()
        state.blobOverride = blob == .idle ? nil : blob
        state.statusLabel = label
        if expand { peek(Theme.Peek.start) }
        if let duration = blob.oneShotDuration {
            overrideTask = Task { [weak self] in
                try? await Task.sleep(for: .seconds(duration))
                guard !Task.isCancelled else { return }
                self?.state.blobOverride = nil
            }
        }
    }

    private func clearOverride() {
        overrideTask?.cancel()
        state.blobOverride = nil
    }

    func started(label: String, bundleID: String? = nil, activity: String? = nil) {
        clearTask?.cancel()
        clearOverride()
        let app = bundleID.flatMap(TargetApp.resolve) ?? TargetApp.frontmost()
        state.task = AgentTask(label: label, app: app, activity: activity)
        onStarted?()
        peek(Theme.Peek.start)
    }

    func progress(activity: String, bundleID: String? = nil) {
        guard var task = state.task else { return }
        clearOverride()
        task.activity = activity
        if let bundleID, bundleID != task.app?.bundleID, let app = TargetApp.resolve(bundleID: bundleID) {
            task.app = app
            peek(Theme.Peek.appChange)
        }
        state.task = task
    }

    /// A multi-step task's checklist; the notch grows a few rows for it (no peek: it would cover what Autm clicks).
    func steps(_ steps: [TaskStep]) {
        guard var task = state.task else { return }
        task.steps = steps
        state.task = task
    }

    func finished(ok: Bool, summary: String? = nil) {
        guard var task = state.task else { return }
        clearOverride()
        task.phase = ok ? .done(summary: summary) : .failed(message: summary)
        state.task = task
        state.history.insert(TaskRecord(label: task.label, summary: summary, ok: ok, at: .now), at: 0)
        if state.history.count > 20 { state.history.removeLast() }
        onFinished?(summary, ok)
        let duration = ok ? Theme.Peek.done : Theme.Peek.failed
        peek(duration)

        // clear once the peek has closed, but never while the user is looking at it
        clearTask?.cancel()
        clearTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(duration + Theme.Peek.grace))
            if self?.state.hovering == true {
                while self?.state.hovering == true, !Task.isCancelled {
                    try? await Task.sleep(for: .milliseconds(200))
                }
                try? await Task.sleep(for: .seconds(Theme.Peek.grace))
            }
            guard !Task.isCancelled, let self, !self.state.isWorking else { return }
            self.state.task = nil
        }
    }

    /// Open the notch for `seconds`; a newer peek replaces an older one. Hover is separate.
    func peek(_ seconds: TimeInterval) {
        peekTask?.cancel()
        state.pinned = true
        peekTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled else { return }
            self?.state.pinned = false
        }
    }
}
