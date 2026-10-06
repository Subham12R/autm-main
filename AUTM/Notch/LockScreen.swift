import AppKit
import SwiftUI

/// SkyLight, the window server's private framework: a space at an absolute level above the lock screen,
/// and moving a window into it. That is the only way a third-party window shows while the Mac is locked
/// (the same way the lock-screen players of other notch apps do it). Looked up at run time, so a macOS
/// that changes it just means no lock-screen panels, never a crash.
@MainActor
enum SkyLight {
    private typealias MainConnection = @convention(c) () -> Int32
    private typealias SpaceCreate = @convention(c) (Int32, Int32, Int32) -> Int32
    private typealias SpaceSetAbsoluteLevel = @convention(c) (Int32, Int32, Int32) -> Int32
    private typealias ShowSpaces = @convention(c) (Int32, CFArray) -> Int32
    private typealias AddWindowsAndRemoveFromSpaces = @convention(c) (Int32, Int32, CFArray, Int32) -> Int32

    private static let handle = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_LAZY)

    private static func symbol<T>(_ name: String, as: T.Type) -> T? {
        guard let handle, let sym = dlsym(handle, name) else { return nil }
        return unsafeBitCast(sym, to: T.self)
    }

    /// Level 100: above the lock screen's own windows (the shield is lower).
    private static let lockLevel: Int32 = 100

    /// The connection and the space, made once.
    private static let space: (connection: Int32, id: Int32)? = {
        guard let main = symbol("SLSMainConnectionID", as: MainConnection.self),
              let create = symbol("SLSSpaceCreate", as: SpaceCreate.self),
              let level = symbol("SLSSpaceSetAbsoluteLevel", as: SpaceSetAbsoluteLevel.self),
              let show = symbol("SLSShowSpaces", as: ShowSpaces.self) else {
            FileLog.write("lock", "SkyLight isn't available: no lock-screen panels")
            return nil
        }
        let connection = main()
        let id = create(connection, 1, 0)
        guard id != 0 else { return nil }
        _ = level(connection, id, lockLevel)
        _ = show(connection, [NSNumber(value: id)] as CFArray)
        return (connection, id)
    }()

    static var available: Bool { space != nil }

    /// Put the window in the space above the lock screen. It stays there until it closes.
    @discardableResult
    static func delegate(_ window: NSWindow) -> Bool {
        guard let space, let add = symbol("SLSSpaceAddWindowsAndRemoveFromSpaces", as: AddWindowsAndRemoveFromSpaces.self)
        else { return false }
        return add(space.connection, space.id, [NSNumber(value: window.windowNumber)] as CFArray, 7) == 0
    }
}

/// While the Mac is locked: what's playing (art, title, progress, back / play / next) as a card low on the
/// screen, and the notch's live activity (art and equalizer, or a running timer) at the notch. Both are
/// made when the screen locks and closed when it unlocks, so the normal notch never leaves its own space.
@MainActor
final class LockScreen {
    static let shared = LockScreen()

    private var hub: HubModel?
    private var state: NotchState?
    private var panels: [NSPanel] = []
    private(set) var locked = false

    func start(hub: HubModel, state: NotchState) {
        self.hub = hub
        self.state = state
        let center = DistributedNotificationCenter.default()
        center.addObserver(forName: .init("com.apple.screenIsLocked"), object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.didLock() }
        }
        center.addObserver(forName: .init("com.apple.screenIsUnlocked"), object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.didUnlock() }
        }
        // -AUTMLockPreview YES: show the panels for 20 s without locking (to look at them)
        if UserDefaults.standard.bool(forKey: "AUTMLockPreview") {
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(3))
                self?.show(preview: true)
                try? await Task.sleep(for: .seconds(20))
                self?.hide()
            }
        }
    }

    private func didLock() {
        locked = true
        guard hub?.settings.lockScreen ?? false else { return }
        hub?.music.refresh()
        show(preview: false)
    }

    private func didUnlock() {
        locked = false
        hide()
    }

    private func show(preview: Bool) {
        hide()
        guard let hub, let state else { return }
        guard preview || SkyLight.available else { return }
        let screen = NSScreen.screens.first { $0.safeAreaInsets.top > 0 } ?? NSScreen.main ?? NSScreen.screens[0]

        let cardSize = CGSize(width: 400, height: 132)
        let card = panel(CGRect(x: screen.frame.midX - cardSize.width / 2,
                                y: screen.frame.minY + screen.frame.height * 0.24,
                                width: cardSize.width, height: cardSize.height),
                         LockPlayerCard(hub: hub), interactive: true)
        let pill = CGSize(width: state.collapsedSize.width + 40, height: max(state.collapsedSize.height, 32))
        let notch = panel(CGRect(x: screen.frame.midX - pill.width / 2, y: screen.frame.maxY - pill.height,
                                 width: pill.width, height: pill.height),
                          LockNotch(hub: hub, size: pill, hardware: state.hasHardwareNotch), interactive: false)
        for p in [card, notch] {
            p.orderFrontRegardless()
            if !preview { SkyLight.delegate(p) }
        }
        panels = [card, notch]
        FileLog.write("lock", preview ? "lock-screen preview" : "showing on the lock screen")
    }

    private func hide() {
        panels.forEach { $0.orderOut(nil); $0.close() }
        panels = []
    }

    private func panel(_ frame: CGRect, _ view: some View, interactive: Bool) -> NSPanel {
        let p = NSPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.isReleasedWhenClosed = false
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.level = .screenSaver
        p.ignoresMouseEvents = !interactive
        p.hidesOnDeactivate = false
        p.canBecomeVisibleWithoutLogin = true
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        let host = NSHostingView(rootView: view.environment(\.colorScheme, .dark))
        host.sizingOptions = []
        p.contentView = host
        return p
    }
}

#if DEBUG
extension LockScreen {
    /// For HubSnapshot: both lock-screen pieces as they'd sit on a locked screen.
    static func snapshot(hub: HubModel, state: NotchState) -> some View {
        ZStack(alignment: .top) {
            LinearGradient(colors: [Color(red: 0.10, green: 0.16, blue: 0.42), Color(red: 0.03, green: 0.04, blue: 0.12)],
                           startPoint: .top, endPoint: .bottom)
            Text("Wed 7 Oct  21:01").font(.system(size: 22, weight: .semibold)).foregroundStyle(.white.opacity(0.85))
                .padding(.top, 60)
            LockNotch(hub: hub, size: CGSize(width: state.collapsedSize.width + 40, height: 32), hardware: true)
            LockPlayerCard(hub: hub).frame(width: 400, height: 132).padding(.top, 300)
        }
        .environment(\.colorScheme, .dark)
    }
}
#endif

/// The lock screen's player: a dark glass card with the art, the song, a progress line and the controls.
/// Nothing playing: a quiet line with the time of a running timer, or nothing at all.
private struct LockPlayerCard: View {
    let hub: HubModel

    var body: some View {
        let music = hub.music
        Group {
            if let track = music.track {
                TimelineView(.periodic(from: .now, by: 1)) { ctx in
                    let pos = music.position(at: ctx.date)
                    VStack(spacing: 10) {
                        HStack(spacing: 12) {
                            Group {
                                if let art = music.artwork {
                                    Image(nsImage: art).resizable().scaledToFill()
                                } else {
                                    Image(systemName: "music.note").font(.system(size: 20, weight: .semibold))
                                        .foregroundStyle(.white.opacity(0.6))
                                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                                        .background(.white.opacity(0.08))
                                }
                            }
                            .frame(width: 52, height: 52)
                            .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))
                            VStack(alignment: .leading, spacing: 2) {
                                Text(track.title).font(.system(size: 15, weight: .bold)).tracking(-0.3)
                                    .foregroundStyle(.white).lineLimit(1)
                                Text(track.artist).font(.system(size: 12.5, weight: .medium))
                                    .foregroundStyle(.white.opacity(0.6)).lineLimit(1)
                            }
                            Spacer(minLength: 8)
                            Equalizer(paused: !music.playing)
                                .frame(width: 18, height: 14)
                        }
                        HStack(spacing: 8) {
                            Text(TimerStore.format(pos)).font(.system(size: 10.5, weight: .semibold).monospacedDigit())
                                .foregroundStyle(.white.opacity(0.5))
                            GeometryReader { g in
                                Capsule().fill(.white.opacity(0.15))
                                    .overlay(alignment: .leading) {
                                        Capsule().fill(.white.opacity(0.85))
                                            .frame(width: g.size.width * (track.duration > 0 ? min(1, pos / track.duration) : 0))
                                    }
                            }
                            .frame(height: 4)
                            Text("-" + TimerStore.format(max(0, track.duration - pos)))
                                .font(.system(size: 10.5, weight: .semibold).monospacedDigit())
                                .foregroundStyle(.white.opacity(0.5))
                        }
                        HStack(spacing: 34) {
                            control("backward.fill", 17) { music.previous() }
                            control(music.playing ? "pause.fill" : "play.fill", 24) { music.playPause() }
                            control("forward.fill", 17) { music.next() }
                        }
                    }
                }
                .padding(.horizontal, 16).padding(.vertical, 12)
                .background {
                    ZStack {
                        RoundedRectangle(cornerRadius: 24, style: .continuous).fill(.black.opacity(0.55))
                        RoundedRectangle(cornerRadius: 24, style: .continuous).fill(.ultraThinMaterial).opacity(0.5)
                    }
                }
                .overlay(RoundedRectangle(cornerRadius: 24, style: .continuous).strokeBorder(.white.opacity(0.12), lineWidth: 1))
                .transition(.opacity.combined(with: .scale(scale: 0.96)))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
        .animation(.smooth, value: music.track?.title)
    }

    private func control(_ symbol: String, _ size: CGFloat, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: size, weight: .bold)).foregroundStyle(.white)
                .frame(width: 40, height: 32).contentShape(Rectangle())
        }
        .buttonStyle(PressableStyle())
    }
}

/// The closed notch on the lock screen: the song's art and an equalizer in the wings, or a running timer.
private struct LockNotch: View {
    let hub: HubModel
    let size: CGSize
    let hardware: Bool

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            let timer = hub.timers.featured
            let music = hub.music
            HStack(spacing: 0) {
                Group {
                    if music.playing, let art = music.artwork {
                        Image(nsImage: art).resizable().scaledToFill()
                            .frame(width: 18, height: 18)
                            .clipShape(RoundedRectangle(cornerRadius: 4.5, style: .continuous))
                    } else if timer != nil {
                        Image(systemName: "timer").font(.system(size: 11, weight: .bold)).foregroundStyle(Glass.amber)
                    }
                }
                .frame(width: 36)
                Spacer()
                Group {
                    if let timer {
                        Text(TimerStore.format(timer.remaining(at: ctx.date)))
                            .font(.system(size: 11.5, weight: .semibold).monospacedDigit()).foregroundStyle(Glass.amber)
                    } else if music.playing {
                        Equalizer().frame(width: 16, height: 12)
                    }
                }
                .frame(width: 44)
            }
            .padding(.horizontal, 6)
            .frame(width: size.width, height: size.height)
            .background(NotchShape(topRadius: Theme.collapsedRadii.top, bottomRadius: Theme.collapsedRadii.bottom, floating: !hardware)
                .fill(.black))
            .opacity(music.playing || timer != nil ? 1 : 0)
        }
    }
}
