import AppKit
@preconcurrency import ApplicationServices

/// "Learn this": watches you demonstrate a flow and records each step as the exact element you
/// used plus a flat snapshot before and after. Needs only Accessibility; Screen Recording adds an
/// optional screenshot per step (deleted once learning finishes).
///
/// - Clicks: a global mouse-down monitor, then `AXUIElementCopyElementAtPosition` for the element.
/// - Typing: AXValueChanged on the focused field, coalesced into one `type` step per field
///   (never the value of a secure field).
/// - Menu picks, new windows and sheets: an AXObserver on the frontmost app.
/// - Shortcuts: a global key-down monitor for combos with ⌘/⌃/⌥ and return/escape/tab.
nonisolated final class Recorder: @unchecked Sendable {
    static let shared = Recorder()

    private let lock = NSLock()
    private let queue = DispatchQueue(label: "autm.recorder", qos: .userInitiated)
    private var active = false
    private var screenshots = false
    private var steps: [RecordedStep] = []
    private var pendingType: (element: AXUIElement, index: Int)?
    private var lastSnapshot: [AXNode] = []
    private var inFlight = 0
    private var observer: AXObserver?
    private var observedPID: pid_t = 0
    private var monitors: [Any] = []
    private var activation: NSObjectProtocol?

    static var folder: URL { FileManager.default.temporaryDirectory.appendingPathComponent("autm-learn", isDirectory: true) }

    // MARK: lifecycle

    func start(screenshots: Bool) async throws {
        guard AXIsProcessTrusted() else { throw AXTree.Failure.notTrusted }
        let alreadyActive = lock.withLock {
            let was = active
            active = true
            self.screenshots = screenshots && Permission.screenRecording.currentStatus == .granted
            steps = []
            pendingType = nil
            inFlight = 0
            return was
        }
        guard !alreadyActive else { return }
        queue.async { self.lastSnapshot = Self.flatSnapshot() }
        await MainActor.run { self.install() }
    }

    func stop(discard: Bool) async -> [RecordedStep] {
        guard lock.withLock({ active }) else { return [] }
        await MainActor.run { self.uninstall() }
        queue.sync { self.flushType() }
        // let after-snapshots and screenshots that are still running land (at most ~1.5 s)
        for _ in 0..<15 where lock.withLock({ inFlight }) > 0 {
            try? await Task.sleep(for: .milliseconds(100))
        }
        let result: [RecordedStep] = lock.withLock {
            active = false
            defer { steps = [] }
            return steps
        }
        if discard {
            Self.deleteScreenshots()
            return []
        }
        return result
    }

    static func deleteScreenshots() {
        try? FileManager.default.removeItem(at: folder)
    }

    // MARK: monitors (main thread)

    @MainActor private func install() {
        let mouse = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] event in
            guard let self else { return }
            let point = Self.topLeft(NSEvent.mouseLocation)
            let right = event.type == .rightMouseDown
            self.queue.async { self.mouseDown(at: point, right: right) }
        }
        let keys = NSEvent.addGlobalMonitorForEvents(matching: [.keyDown]) { [weak self] event in
            guard let self, let combo = Self.combo(event) else { return }
            self.queue.async { self.keyCombo(combo) }
        }
        monitors = [mouse, keys].compactMap { $0 }
        activation = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak self] note in
            guard let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication else { return }
            let pid = app.processIdentifier
            MainActor.assumeIsolated { self?.observe(pid) }        // delivered on .main
        }
        if let front = NSWorkspace.shared.frontmostApplication { observe(front.processIdentifier) }
    }

    @MainActor private func uninstall() {
        monitors.forEach { NSEvent.removeMonitor($0) }
        monitors = []
        if let activation { NSWorkspace.shared.notificationCenter.removeObserver(activation) }
        activation = nil
        stopObserving()
    }

    /// NSEvent's bottom-left screen coordinates -> AX/CGEvent top-left coordinates.
    @MainActor private static func topLeft(_ p: NSPoint) -> CGPoint {
        let height = NSScreen.screens.first?.frame.height ?? 0
        return CGPoint(x: p.x, y: height - p.y)
    }

    private static func combo(_ event: NSEvent) -> String? {
        let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
        let special: [UInt16: String] = [36: "return", 53: "escape", 48: "tab", 51: "delete", 123: "left",
                                         124: "right", 125: "down", 126: "up"]
        let key = special[event.keyCode] ?? event.charactersIgnoringModifiers?.lowercased() ?? ""
        guard !key.isEmpty else { return nil }
        var mods: [String] = []
        if flags.contains(.command) { mods.append("cmd") }
        if flags.contains(.control) { mods.append("ctrl") }
        if flags.contains(.option) { mods.append("opt") }
        if flags.contains(.shift) { mods.append("shift") }
        let hasCommandish = flags.contains(.command) || flags.contains(.control) || flags.contains(.option)
        guard hasCommandish || special[event.keyCode] != nil else { return nil }   // plain typing comes from value changes
        if flags.contains(.option) && (key == "escape" || key == " ") { return nil }  // our own stop / talk keys
        if !hasCommandish && (key == "delete" || ["left", "right", "up", "down"].contains(key)) { return nil }
        return (mods + [key]).joined(separator: "+")
    }

    // MARK: AX observer

    @MainActor private func observe(_ pid: pid_t) {
        guard pid != getpid(), pid != observedPID else { return }
        stopObserving()
        var created: AXObserver?
        let callback: AXObserverCallback = { _, element, name, _ in
            let note = name as String
            Recorder.shared.queue.async { Recorder.shared.notification(note, element: element) }
        }
        guard AXObserverCreate(pid, callback, &created) == .success, let created else { return }
        let app = AXUIElementCreateApplication(pid)
        for name in [kAXValueChangedNotification, kAXFocusedUIElementChangedNotification, kAXMenuItemSelectedNotification,
                     kAXWindowCreatedNotification, kAXSheetCreatedNotification] {
            AXObserverAddNotification(created, app, name as CFString, nil)
        }
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(created), .defaultMode)
        observer = created
        observedPID = pid
    }

    @MainActor private func stopObserving() {
        if let observer {
            CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .defaultMode)
        }
        observer = nil
        observedPID = 0
    }

    // MARK: events (recorder queue)

    private var isActive: Bool { lock.withLock { active } }

    private func mouseDown(at point: CGPoint, right: Bool) {
        guard isActive else { return }
        var hit: AXUIElement?
        guard AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(point.x), Float(point.y), &hit) == .success,
              let hit else { return }
        var pid: pid_t = 0
        AXUIElementGetPid(hit, &pid)
        guard pid != getpid() else { return }                 // clicks on the notch itself
        let target = Self.actionable(hit)
        let role = AXTree.copy(target, kAXRoleAttribute) as? String ?? ""
        if role == "AXMenuItem" || role == "AXMenuBarItem" || role == "AXMenu" { return }   // the pick arrives as a notification
        flushType()
        var element = AXTree.describe(target)
        element.children = []
        record(RecordedStep(kind: .click, app: Self.bundleID(pid), ts: Date().timeIntervalSince1970, element: element,
                            value: right ? "right" : nil))
    }

    private func keyCombo(_ combo: String) {
        guard isActive else { return }
        flushType()
        let pid = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
        record(RecordedStep(kind: .key, app: Self.bundleID(pid), ts: Date().timeIntervalSince1970, value: combo))
    }

    private func notification(_ name: String, element: AXUIElement) {
        guard isActive else { return }
        var pid: pid_t = 0
        AXUIElementGetPid(element, &pid)
        let now = Date().timeIntervalSince1970
        switch name {
        case kAXValueChangedNotification:
            let node = AXTree.describe(element)
            guard node.kind == "field" || node.kind == "search" else { return }
            let secure = (AXTree.copy(element, kAXSubroleAttribute) as? String) == kAXSecureTextFieldSubrole
            let value = secure ? nil : AXTree.stringValue(AXTree.copy(element, kAXValueAttribute))
            lock.withLock {
                if let p = pendingType, CFEqual(p.element, element), p.index < steps.count {
                    steps[p.index].value = value                      // still typing in the same field
                    steps[p.index].ts = now
                } else {
                    var bare = node
                    bare.children = []
                    bare.value = nil
                    steps.append(RecordedStep(kind: .type, app: Self.bundleID(pid), ts: now, element: bare, value: value,
                                              before: lastSnapshot))
                    pendingType = (element, steps.count - 1)
                }
            }
        case kAXFocusedUIElementChangedNotification:
            if let p = lock.withLock({ pendingType }), !CFEqual(p.element, element) { flushType() }
        case kAXMenuItemSelectedNotification:
            flushType()
            var node = AXTree.describe(element)
            node.children = []
            let path = [node.context, node.title].compactMap { $0 }.joined(separator: " › ")
            record(RecordedStep(kind: .menu, app: Self.bundleID(pid), ts: now, element: node, value: path))
        case kAXWindowCreatedNotification, kAXSheetCreatedNotification:
            var node = AXTree.describe(element)
            node.children = []
            record(RecordedStep(kind: .window, app: Self.bundleID(pid), ts: now, element: node))
        default:
            break
        }
    }

    /// Close the current `type` step: take its after-snapshot now.
    private func flushType() {
        guard let p = lock.withLock({ () -> (element: AXUIElement, index: Int)? in
            defer { pendingType = nil }
            return pendingType
        }) else { return }
        finish(index: p.index, delay: 0)
    }

    /// Append a step with the latest snapshot as `before`; fill `after` once the app has reacted.
    private func record(_ step: RecordedStep) {
        var step = step
        let index: Int = lock.withLock {
            step.before = lastSnapshot
            steps.append(step)
            return steps.count - 1
        }
        finish(index: index, delay: 0.4)
    }

    private func finish(index: Int, delay: Double) {
        lock.withLock { inFlight += 1 }
        queue.asyncAfter(deadline: .now() + delay) {
            let after = Self.flatSnapshot()
            let shoot = self.lock.withLock { () -> Bool in
                self.lastSnapshot = after
                if index < self.steps.count { self.steps[index].after = after }
                return self.screenshots
            }
            guard shoot else {
                self.lock.withLock { self.inFlight -= 1 }
                return
            }
            Task {
                let path = await Self.screenshot()
                self.lock.withLock {
                    if index < self.steps.count { self.steps[index].screenshot = path }
                    self.inFlight -= 1
                }
            }
        }
    }

    // MARK: helpers

    /// A click on a label/image inside a button or row means that button or row.
    private static func actionable(_ element: AXUIElement) -> AXUIElement {
        let passive: Set<String> = ["AXStaticText", "AXImage", "AXGroup", "AXUnknown"]
        var current = element
        for _ in 0..<4 {
            let role = AXTree.copy(current, kAXRoleAttribute) as? String ?? ""
            guard passive.contains(role), let parent = AXTree.copy(current, kAXParentAttribute) else { return current }
            let p = parent as! AXUIElement
            let prole = AXTree.copy(p, kAXRoleAttribute) as? String ?? ""
            if ["AXButton", "AXRow", "AXCell", "AXLink", "AXMenuItem", "AXCheckBox", "AXRadioButton", "AXTab",
                "AXPopUpButton"].contains(prole) {
                return p
            }
            current = p
        }
        return element
    }

    private static func bundleID(_ pid: pid_t) -> String {
        NSRunningApplication(processIdentifier: pid)?.bundleIdentifier ?? "unknown"
    }

    /// The frontmost app's useful nodes, flattened and childless (labelled or interactive), max 150.
    static func flatSnapshot() -> [AXNode] {
        guard let snap = try? AXTree.snapshot(app: "frontmost", maxDepth: 25, maxNodes: 600, register: false) else {
            return []
        }
        var out: [AXNode] = []
        func walk(_ nodes: [AXNode]) {
            for n in nodes where out.count < 150 {
                let keep = !["group", "window", "image"].contains(n.kind ?? "group") || (n.kind == "window" && n.title != nil)
                if keep && (n.label != nil || n.title != nil || n.value != nil || n.kind != "text") {
                    var flat = n
                    flat.children = []
                    out.append(flat)
                }
                walk(n.children)
            }
        }
        walk(snap.nodes)
        return out
    }

    private static func screenshot() async -> String? {
        guard let path = try? await ScreenCapture.capture(target: .window, scale: 0.5).path else { return nil }
        // ScreenCapture prunes its own folder after a minute; keep ours until learning finishes
        let fm = FileManager.default
        try? fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let dest = folder.appendingPathComponent(URL(fileURLWithPath: path).lastPathComponent)
        do {
            try fm.moveItem(at: URL(fileURLWithPath: path), to: dest)
            return dest.path
        } catch {
            return nil
        }
    }
}
