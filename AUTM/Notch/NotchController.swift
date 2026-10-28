import AppKit
import SwiftUI

extension NSScreen {
    /// Hardware notch size, or nil on Macs without one.
    var notchSize: CGSize? {
        guard safeAreaInsets.top > 0,
              let l = auxiliaryTopLeftArea,
              let r = auxiliaryTopRightArea else { return nil }
        return CGSize(width: frame.width - l.width - r.width, height: safeAreaInsets.top)
    }
}

@MainActor
final class NotchController {
    let state = NotchState()
    let hubSettings = HubSettings()
    lazy var feed = TaskFeed(state: state)
    lazy var hub = HubModel(state: state, settings: hubSettings)
    private var panel: NotchPanel?
    private var monitors: [Any] = []
    private var demo: Task<Void, Never>?

    func start() {
        let p = NotchPanel(contentRect: .zero,
                           styleMask: [.borderless, .nonactivatingPanel],
                           backing: .buffered, defer: false)
        p.isFloatingPanel = true
        p.level = .mainMenu + 1
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.hidesOnDeactivate = false
        p.ignoresMouseEvents = true      // transparent area must never eat clicks
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        p.becomesKeyOnlyIfNeeded = true
        p.allowsKey = { [state] in state.expanded && state.showsHub && !state.isWorking }

        let host = NSHostingView(rootView: NotchView(state: state, hub: hub))
        host.sizingOptions = []          // don't let SwiftUI resize the window
        p.contentView = host
        panel = p

        placePanel()
        p.orderFrontRegardless()

        hub.start()
        LockScreen.shared.start(hub: hub, state: state)
        Basket.shared.moveToShelf = { [hub] urls in urls.forEach(hub.shelf.addFile) }
        feed.onStarted = { [weak self] in self?.releaseKeyboard() }
        feed.onFinished = { [hub] summary, ok in hub.taskFinished(summary: summary, ok: ok) }

        // Hover is driven from mouse position, not SwiftUI .onHover,
        // because the panel ignores mouse events while collapsed.
        if let g = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved, .leftMouseDragged, .leftMouseUp], handler: { [weak self] e in
            let type = e.type
            Task { @MainActor in
                self?.updateHover()
                self?.watchDrag(type)
            }
        }) { monitors.append(g) }
        if let l = NSEvent.addLocalMonitorForEvents(matching: .mouseMoved, handler: { [weak self] event in
            Task { @MainActor in self?.updateHover() }
            return event
        }) { monitors.append(l) }

        NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.placePanel() }   // delivered on .main
        }

        watchAppearance()
        FullScreen.shared.start()
        watchFullScreen()

        #if DEBUG
        if DemoTimeline.isEnabled {
            demo = Task { [feed] in await DemoTimeline.run(feed) }
        }
        #endif
    }

    private func placePanel() {
        guard let panel else { return }
        let screen = NSScreen.screens.first { $0.safeAreaInsets.top > 0 }
            ?? NSScreen.main ?? NSScreen.screens[0]
        let notch = screen.notchSize ?? Theme.fallbackNotch
        let floating = Appearance.shared.mode == .floating
        state.hasHardwareNotch = screen.notchSize != nil
        state.floating = floating
        if floating {                                          // an island under the menu bar
            let menuBar = screen.frame.maxY - screen.visibleFrame.maxY
            state.topInset = max(menuBar, notch.height) + Theme.floatGap
            state.collapsedSize = CGSize(width: Theme.floatingNotch.width + 2 * Theme.wing, height: Theme.floatingNotch.height)
        } else {
            state.topInset = 0
            state.collapsedSize = CGSize(width: notch.width + 2 * Theme.wing, height: notch.height)
        }

        panel.setFrame(CGRect(x: screen.frame.midX - Theme.panelSize.width / 2,
                              y: screen.frame.maxY - Theme.panelSize.height,
                              width: Theme.panelSize.width,
                              height: Theme.panelSize.height),
                       display: true)
    }

    /// Notch or floating island: re-place it when that changes in Settings.
    private func watchAppearance() {
        withObservationTracking {
            _ = Appearance.shared.mode
        } onChange: { [weak self] in
            let controller = self           // a let, so the hop to the main actor captures no var
            Task { @MainActor in
                controller?.placePanel()
                controller?.watchAppearance()
            }
        }
    }

    /// Out of full-screen spaces unless you're using it: talking, a task running, an approval or a question.
    private func watchFullScreen() {
        withObservationTracking { applyFullScreen() } onChange: { [weak self] in
            let controller = self
            Task { @MainActor in controller?.watchFullScreen() }
        }
    }

    private func applyFullScreen() {
        guard let panel else { return }
        let inUse = state.isVoiceActive || state.voice == .processing || state.speaking || state.isWorking || state.hasPrompt
        let away = FullScreen.shared.active && !inUse
        panel.collectionBehavior = FullScreen.behavior(panel.collectionBehavior, needed: !away)
        if away {
            if panel.isVisible { panel.orderOut(nil) }
        } else if !panel.isVisible {
            panel.orderFrontRegardless()
        }
    }

    /// Bring the notch to life (after onboarding). A short beat first so it reads as an entrance.
    func reveal() {
        guard !state.revealed else { return }
        Task { [state] in
            try? await Task.sleep(for: .milliseconds(350))
            state.revealed = true
        }
    }

    private func updateHover() {
        guard let panel, state.revealed else { return }
        let m = NSEvent.mouseLocation
        let f = panel.frame
        let size = state.expanded ? state.expandedSize : state.restingSize
        let below = state.showsCapsule ? Theme.capsuleGap + Theme.capsuleHeight : 0     // the tab capsule
        let rect = CGRect(x: f.midX - size.width / 2,
                          y: f.maxY - state.topInset - size.height - below,
                          width: size.width, height: size.height + below)
            .insetBy(dx: -Theme.hoverTolerance, dy: -Theme.hoverTolerance)   // also covers the top pixel row

        var inside = rect.contains(m)
        if state.hoverSuppressed {                         // after a drop: closed until the pointer leaves
            if inside && !state.fileDrag { inside = false } else { state.hoverSuppressed = false }
        }
        guard inside != state.hovering else { return }
        state.hovering = inside
        panel.ignoresMouseEvents = !inside   // a peek alone never eats clicks
        if !state.expanded { releaseKeyboard() }
    }

    /// A file, link or text dragged onto the notch opens it on the Shelf, ready for the drop. Only
    /// drags that started since the last mouse-up and carry something count (not moving a window).
    private var dragSeen = NSPasteboard(name: .drag).changeCount

    private func watchDrag(_ type: NSEvent.EventType) {
        let pb = NSPasteboard(name: .drag)
        if type == .leftMouseUp {
            dragSeen = pb.changeCount
            Basket.shared.dragEnded()
            if state.fileDrag {                            // after the drop has landed in its zone
                Task { [state] in
                    try? await Task.sleep(for: .milliseconds(400))
                    state.fileDrag = false
                }
            }
            return
        }
        guard type == .leftMouseDragged else { return }
        let carrying = pb.changeCount != dragSeen && !(pb.types ?? []).isEmpty
        Basket.shared.dragMoved(to: NSEvent.mouseLocation, carrying: carrying && (pb.types ?? []).contains(.fileURL))
        guard carrying, state.hovering, !state.editingHome else { return }
        if !state.fileDrag {
            state.fileDrag = true
            watchDragEnd(pb)
        }
        if !(state.showsHub && state.tab == .shelf) {
            state.tab = .shelf
            state.hubShown = true
            hub.activate(.shelf)
        }
    }

    /// macOS doesn't tell other apps when someone else's drag ends, so watch the mouse button: once it's
    /// up (dropped anywhere, or cancelled), the drop zones go away and the notch can close.
    private func watchDragEnd(_ pb: NSPasteboard) {
        Task { [weak self] in
            while NSEvent.pressedMouseButtons & 1 != 0 {
                try? await Task.sleep(for: .milliseconds(100))
            }
            try? await Task.sleep(for: .milliseconds(300))          // let a drop in a zone land first
            guard let self else { return }
            self.dragSeen = pb.changeCount
            self.state.fileDrag = false
            Basket.shared.dragEnded()
        }
    }

    /// Hand typing back to the app you were in (left the notch, or a task started).
    func releaseKeyboard() {
        guard let panel, panel.isKeyWindow else { return }
        panel.makeFirstResponder(nil)
        panel.resignKey()
    }
}