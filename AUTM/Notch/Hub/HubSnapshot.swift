#if DEBUG
import SwiftUI

/// Debug: renders the open notch on every hub tab (plus the closed notch) to PNGs with
/// an offscreen window, for design review without capturing the screen. To-dos and timers get sample
/// data in a scratch store; everything else is live.
enum HubSnapshot {
    /// The orb sheet only (`-AUTMOrbSnapshot <dir>`), for tuning the shader.
    static func renderOrbs(to dir: URL) async {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? await BlobView.precompile()
        // the orb: every state, every palette, at notch and hero sizes (ImageRenderer draws Metal shaders;
        // a window's cached display doesn't)
        let sheet = VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 14) {
                ForEach(BlobState.allCases) { s in
                    VStack(spacing: 4) {
                        BlobView(size: 72, state: s, paused: true, level: s == .listening ? 0.7 : 0, followsPointer: false)
                        Text(s.rawValue).font(.system(size: 10)).foregroundStyle(.white.opacity(0.6))
                    }
                }
            }
            HStack(spacing: 14) {
                ForEach(AgentStyle.all) { st in BlobView(style: st, size: 56, paused: true, followsPointer: false) }
                BlobView(size: 20, paused: true, followsPointer: false)
                BlobView(size: 16, state: .thinking, paused: true, followsPointer: false)
            }
        }.padding(20).background(Color.black)
        let renderer = ImageRenderer(content: sheet)
        renderer.scale = 2
        if let img = renderer.nsImage, let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff) {
            try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("orbs.png"))
        }
    }

    /// The orb as brand art (`-AUTMBrandSnapshot <dir>`): transparent PNGs straight from the shader, a 1024 px
    /// hero and every palette at 512 px. scripts/brand.py composes the app icon, logo and banner from them.
    static func renderBrand(to dir: URL) async {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? await BlobView.precompile()
        func save(_ view: some View, _ name: String) {
            let renderer = ImageRenderer(content: view)
            renderer.scale = 2
            renderer.isOpaque = false
            if let img = renderer.nsImage, let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff) {
                try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("\(name).png"))
            }
        }
        save(BlobView(style: .default, size: 512, state: .happy, paused: true, followsPointer: false), "orb-hero")
        for st in AgentStyle.all {
            save(BlobView(style: st, size: 256, state: .idle, paused: true, followsPointer: false), "orb-\(st.name)")
        }
    }

    /// The closed notch with each live activity (`-AUTMActivitySnapshot <dir>`): banners (charging, full battery,
    /// a drive, the VPN, AirDrop), timers in the wing, a delivery, on a notched Mac and as the floating island.
    static func renderActivities(to dir: URL) async {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let state = NotchState()
        state.revealed = true
        state.backendConnected = true
        let hub = HubModel(state: state, settings: HubSettings())
        let host = NSHostingView(rootView: NotchView(state: state, hub: hub).background(Color(white: 0.82)))
        host.frame = CGRect(x: 0, y: 0, width: Theme.panelSize.width, height: 140)
        let window = NSWindow(contentRect: host.frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = host
        window.setFrameOrigin(NSPoint(x: -10_000, y: -10_000))
        window.orderFrontRegardless()
        func save(_ name: String) async {
            try? await Task.sleep(for: .milliseconds(800))
            host.layoutSubtreeIfNeeded()
            guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
            host.cacheDisplay(in: host.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("\(name).png"))
        }
        let banners: [(String, ActivityBanner)] = [
            ("charging", ActivityBanner(symbol: "bolt.fill", tint: .green, title: "Charging", subtitle: "Plugged in",
                                        accessory: .value("81%", tint: .green), seconds: 60)),
            ("full", ActivityBanner(symbol: "battery.100percent.bolt", tint: .green, title: "Full Battery",
                                    subtitle: "Your Mac is fully charged", accessory: .value("100%", tint: .green), seconds: 60)),
            ("drive", ActivityBanner(symbol: "externaldrive.fill", tint: .amber, title: "Samsung T7 Shield Portable SSD",
                                     subtitle: "1.82 TB free of 2 TB", accessory: .eject(URL(fileURLWithPath: "/Volumes/T7")), seconds: 60)),
            ("vpn", ActivityBanner(symbol: "network.badge.shield.half.filled", tint: .white, title: "Cloudflare WARP",
                                   subtitle: "Connected", accessory: .value("00:04", tint: .white), seconds: 60)),
            ("airdrop", ActivityBanner(symbol: "dot.radiowaves.left.and.right", tint: .blue, title: "Screenshot 2026-10-07 at 3.41.43 AM.png",
                                       subtitle: "From Subham's iPhone", accessory: .reveal(URL(fileURLWithPath: "/tmp")), seconds: 60)),
        ]
        for (notched, floating) in [(true, false), (false, true)] {
            state.hasHardwareNotch = notched
            state.floating = floating
            state.topInset = floating ? 8 : 0
            state.collapsedSize = floating ? CGSize(width: Theme.floatingNotch.width + 2 * Theme.wing, height: Theme.floatingNotch.height)
                : CGSize(width: 185 + 2 * Theme.wing, height: 32)
            let tag = floating ? "island" : "notch"
            for (name, b) in banners {
                ActivityCenter.shared.show(b)
                await save("\(tag)-banner-\(name)")
            }
            ActivityCenter.shared.dismissBanner()
            hub.timers.start(seconds: 3 * 3600 + 25 * 60, label: "Long")
            await save("\(tag)-timer-long")
            hub.timers.cancelAll()
            NoticeCenter.shared.ingest(NoticeSamples.notice("Zomato", "Your order is out for delivery",
                "Ravi is on the way with your order from Paradise Biryani. Arriving in 12 mins"))
            await save("\(tag)-delivery")
            NoticeCenter.shared.clear()
            hub.shelfActions.external(ShelfActions.Job(title: "AirDrop", detail: "Lyre.png", progress: nil))
            await save("\(tag)-airdrop-sending")
            hub.shelfActions.external(nil)
        }
        // dropped on Convert: the format picker in the open notch
        let sample = FileManager.default.temporaryDirectory.appendingPathComponent("Lyre.png")
        if let tiff = NSImage(systemSymbolName: "music.note", accessibilityDescription: nil)?.tiffRepresentation,
           let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) { try? png.write(to: sample) }
        state.floating = false
        state.collapsedSize = CGSize(width: 185 + 2 * Theme.wing, height: 32)
        host.frame = CGRect(origin: .zero, size: Theme.panelSize)
        window.setContentSize(Theme.panelSize)
        state.tab = .shelf
        hub.shelfActions.choosing = [sample]
        state.choosingFormat = true
        await save("open-convert-picker")
        NSApp.terminate(nil)
    }

    static func render(to dir: URL) async {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let state = NotchState()
        state.revealed = true
        state.backendConnected = true
        state.hasHardwareNotch = true
        state.collapsedSize = CGSize(width: 185 + 2 * Theme.wing, height: 32)
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("autm-hub-todos.json")
        try? FileManager.default.removeItem(at: scratch)
        let todos = TodoStore(url: scratch)
        todos.add("Update landing page")
        if let t = todos.add("Setup Resend") { todos.toggleStar(t.id) }
        if let t = todos.add("Reply to Nikhil") { todos.toggleDone(t.id) }
        let hub = HubModel(state: state, settings: HubSettings(), todos: todos)
        hub.music.start()
        hub.timers.start(seconds: 25 * 60, label: "Focus")
        hub.timers.start(seconds: 5 * 60)
        hub.received(ChatReply(text: "Hi! Ask me anything, or tell me what to do.", task: false))
        await hub.weather.refresh()
        let t0 = Date.now
        await hub.usage.refresh()
        NSLog("hub snapshot: usage scan took %.1fs", Date.now.timeIntervalSince(t0))
        let t1 = Date.now
        await hub.usage.refresh()
        NSLog("hub snapshot: usage rescan (cached) took %.1fs", Date.now.timeIntervalSince(t1))
        hub.calendar.reload()
        hub.system.startBattery()
        hub.system.sample()
        try? await Task.sleep(for: .seconds(1.2))
        hub.system.sample()

        // a real hosting view in an offscreen window: unlike ImageRenderer it draws text fields and scroll views
        let host = NSHostingView(rootView: NotchView(state: state, hub: hub).background(Color(white: 0.82)))
        host.frame = CGRect(origin: .zero, size: Theme.panelSize)
        let window = NSWindow(contentRect: host.frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = host
        window.setFrameOrigin(NSPoint(x: -10_000, y: -10_000))
        window.orderFrontRegardless()

        func save(_ name: String) async {
            try? await Task.sleep(for: .milliseconds(700))         // let the springs settle
            host.layoutSubtreeIfNeeded()
            guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
            host.cacheDisplay(in: host.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("\(name).png"))
        }

        await renderOrbs(to: dir)

        await save("closed")
        // live notifications: a delivery and a ride in progress, plus an ordinary one
        let center = NoticeCenter.shared
        center.ingest(NoticeSamples.notice("Messages", "Aditi", "See you at 8!", ago: 300))
        center.ingest(NoticeSamples.notice("Uber", "Your driver is arriving", "Suresh is 3 mins away in a white Dzire. Share OTP 4821 to start the trip", ago: 30))
        center.ingest(NoticeSamples.notice("Zomato", "Your order is out for delivery", "Ravi is on the way with your order from Paradise Biryani. Arriving in 12 mins"))
        await save("closed-delivery")
        state.task = AgentTask(label: "what's on my screen", activity: "Looking at your screen")
        await save("closed-working")
        // Autopilot mid-task: the agent row with its checklist
        var pilot = AgentTask(label: "order a usb c hub on amazon", activity: "Add to Cart")
        pilot.steps = [TaskStep(text: "Opened amazon.in search for “usb c hub”", state: .done),
                       TaskStep(text: "Skipped the sponsored results", state: .done),
                       TaskStep(text: "Opened Anker 7-in-1 USB-C Hub", state: .done),
                       TaskStep(text: "Add to Cart", state: .active)]
        state.task = pilot
        state.pinned = true
        await save("agent-autopilot")
        state.pinned = false
        state.task = nil
        // the lock screen: the player card and the notch over a stand-in wallpaper
        let lockHost = NSHostingView(rootView: LockScreen.snapshot(hub: hub, state: state))
        lockHost.frame = CGRect(x: 0, y: 0, width: 900, height: 560)
        window.setContentSize(lockHost.frame.size)
        window.contentView = lockHost
        try? await Task.sleep(for: .seconds(1.2))
        lockHost.layoutSubtreeIfNeeded()
        if let rep = lockHost.bitmapImageRepForCachingDisplay(in: lockHost.bounds) {
            lockHost.cacheDisplay(in: lockHost.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("lock-screen.png"))
        }
        window.setContentSize(Theme.panelSize)
        window.contentView = host
        state.level = .init(kind: .volume, value: 0.69, micMuted: false)
        await save("closed-volume")
        state.level = .init(kind: .brightness, value: 0.31)
        await save("closed-brightness")
        state.level = nil
        state.hubPinned = true
        for tab in WidgetID.allCases {
            state.tab = tab
            hub.activate(tab)
            await save("hub-\(tab.rawValue)")
        }
        // a file dragged over the notch: the Shelf's drop zones
        state.tab = .shelf
        hub.activate(.shelf)
        state.fileDrag = true
        await save("hub-shelf-drop")
        state.fileDrag = false
        // the teleprompter mid-read: paused (controls showing), then running (no tab bar)
        state.tab = .prompter
        hub.prompter.preview("""
            Hi, I'm Subham, and this is Autm. It lives in the notch of your Mac.

            You ask, and it does the thing. Play a song, move a meeting, find that PDF from yesterday. Everything runs on this Mac, so nothing you say leaves it.

            Today I want to show you three things it does better than any assistant I've used.
            """, position: 17, running: false)
        await save("hub-prompter-paused")
        hub.prompter.preview(hub.prompter.script, position: 24, running: true)
        await save("hub-prompter-reading")
        hub.prompter.preview("", position: 0, running: false)
        // Clef opened the weather and is answering on top of it
        state.task = AgentTask(label: "what's the weather", phase: .done(summary: hub.weather.summary))
        state.hubShown = true
        state.tab = .weather
        await save("hub-clef-answer")
        // the learning glow, over a stand-in desktop
        let glowHost = NSHostingView(rootView: ZStack {
            LinearGradient(colors: [Color(white: 0.86), Color(white: 0.72)], startPoint: .top, endPoint: .bottom)
            GlowEdges(visible: true)
        })
        glowHost.frame = CGRect(x: 0, y: 0, width: 960, height: 600)
        window.setContentSize(glowHost.frame.size)
        window.contentView = glowHost
        try? await Task.sleep(for: .seconds(1.2))
        glowHost.layoutSubtreeIfNeeded()
        if let rep = glowHost.bitmapImageRepForCachingDisplay(in: glowHost.bounds) {
            glowHost.cacheDisplay(in: glowHost.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent("learning-glow.png"))
        }
        NSApp.terminate(nil)
    }
}
#endif
