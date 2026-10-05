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
        state.hasHardwareNotch = screen.notchSize != nil
        state.collapsedSize = CGSize(width: notch.width + 2 * Theme.wing, height: notch.height)

        panel.setFrame(CGRect(x: screen.frame.midX - Theme.panelSize.width / 2,
                              y: screen.frame.maxY - Theme.panelSize.height,
                              width: Theme.panelSize.width,
                              height: Theme.panelSize.height),
                       display: true)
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
        let rect = CGRect(x: f.midX - size.width / 2,
                          y: f.maxY - size.height,
                          width: size.width, height: size.height)
            .insetBy(dx: -Theme.hoverTolerance, dy: -Theme.hoverTolerance)   // also covers the top pixel row

        let inside = rect.contains(m)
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
            return
        }
        guard type == .leftMouseDragged, state.hovering, pb.changeCount != dragSeen,
              !(pb.types ?? []).isEmpty, !(state.showsHub && state.tab == .shelf) else { return }
        state.tab = .shelf
        state.hubShown = true
        hub.activate(.shelf)
    }

    /// Hand typing back to the app you were in (left the notch, or a task started).
    func releaseKeyboard() {
        guard let panel, panel.isKeyWindow else { return }
        panel.makeFirstResponder(nil)
        panel.resignKey()
    }
}