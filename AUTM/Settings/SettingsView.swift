import EventKit
import SwiftUI

/// Autm's control panel: dark glass, sidebar on the left, one page of glass cards on the right.
struct SettingsView: View {
    @Bindable var model: SettingsModel
    @Bindable var voice: VoiceSettings
    @Bindable var hub: HubSettings
    @AppStorage("AUTMSettingsPage") private var page: Page = .general
    @State private var trail = Trail(pages: [], index: 0)

    /// Pages visited, for back and forward.
    struct Trail { var pages: [Page]; var index: Int }

    private func go(_ step: Int) {
        let i = trail.index + step
        guard trail.pages.indices.contains(i) else { return }
        trail.index = i
        page = trail.pages[i]
    }
    @Environment(\.settingsSnapshot) private var snapshot

    enum Page: String, CaseIterable, Identifiable {
        case general, appearance
        case nowPlaying, calendar, weather, notifications  // live activities
        case notch, shelf, sound, usage                    // the notch
        case voice, dictation, dictionary, snippets, skills, store, shortcuts, models   // assistant
        case privacy, about                                // system
        var id: String { rawValue }

        /// Sidebar group heading (nil: top, no heading).
        var section: String? {
            switch self {
            case .general, .appearance: nil
            case .nowPlaying, .calendar, .weather, .notifications: "Live Activities"
            case .notch, .shelf, .sound, .usage: "Notch"
            case .voice, .dictation, .dictionary, .snippets, .skills, .store, .shortcuts, .models: "Assistant"
            case .privacy, .about: "System"
            }
        }

        var title: String {
            switch self {
            case .general: "General"
            case .appearance: "Appearance"
            case .shelf: "Shelf & Basket"
            case .sound: "Sound"
            case .nowPlaying: "Now Playing"
            case .calendar: "Calendar"
            case .weather: "Weather"
            case .notifications: "Notifications"
            case .notch: "Widgets"
            case .usage: "AI Usage"
            case .voice: "Voice"
            case .dictionary: "Dictionary"
            case .snippets: "Snippets"
            case .dictation: "Dictation"
            case .models: "Models"
            case .skills: "Skills & Autopilot"
            case .store: "Skill Store"
            case .privacy: "Privacy"
            case .shortcuts: "Shortcuts"
            case .about: "About"
            }
        }

        var subtitle: String {
            switch self {
            case .general: "How Autm starts and runs"
            case .appearance: "Glass, notch or island, tabs, accent and the orb"
            case .shelf: "Keep files at hand, zip and convert them"
            case .sound: "Each app's own volume, and where sound plays"
            case .nowPlaying: "Spotify and Music, in the notch"
            case .calendar: "Your day, and meetings about to start"
            case .weather: "Where, and in which units"
            case .notifications: "Deliveries, rides and every app, live in the notch"
            case .notch: "What the open notch shows, and how Autm answers"
            case .usage: "Claude, Codex and Copilot, read on this Mac"
            case .voice: "Talking to Autm"
            case .dictionary: "Words Autm should hear right"
            case .snippets: "Short triggers that expand into longer text"
            case .dictation: "Speak, and it types where your cursor is"
            case .models: "Reflex decides on this Mac; pick what writes and sees"
            case .skills: "What you taught Autm, and how it does long tasks on screen"
            case .store: "Ready-made workflows: rides, shopping, food, routines"
            case .privacy: "What Autm keeps, and how to make it forget"
            case .shortcuts: "Keys that work from any app"
            case .about: "Version and build"
            }
        }

        var symbol: String {
            switch self {
            case .general: "gearshape.fill"
            case .appearance: "paintbrush.fill"
            case .shelf: "tray.full.fill"
            case .sound: "speaker.wave.2.fill"
            case .nowPlaying: "waveform"
            case .calendar: "calendar"
            case .weather: "cloud.sun.fill"
            case .notifications: "bell.badge.fill"
            case .notch: "rectangle.topthird.inset.filled"
            case .usage: "chart.bar.fill"
            case .voice: "waveform"
            case .dictionary: "character.book.closed.fill"
            case .snippets: "text.badge.plus"
            case .dictation: "mic.badge.plus"
            case .models: "cpu.fill"
            case .skills: "graduationcap.fill"
            case .store: "storefront.fill"
            case .privacy: "hand.raised.fill"
            case .shortcuts: "command"
            case .about: "info"
            }
        }

        var color: Color {
            switch self {
            case .general: Color(red: 0.45, green: 0.47, blue: 0.52)
            case .appearance: Color(red: 0.30, green: 0.45, blue: 1.0)
            case .shelf: Color(red: 0.35, green: 0.55, blue: 1.0)
            case .sound: Color(red: 0.95, green: 0.35, blue: 0.55)
            case .nowPlaying: Color(red: 0.96, green: 0.30, blue: 0.45)
            case .calendar: Color(red: 0.94, green: 0.33, blue: 0.27)
            case .weather: Color(red: 0.25, green: 0.60, blue: 0.96)
            case .notifications: Color(red: 0.96, green: 0.30, blue: 0.30)
            case .notch: Color(red: 0.20, green: 0.20, blue: 0.23)
            case .usage: Color(red: 0.06, green: 0.70, blue: 0.50)
            case .voice: Color(red: 0.56, green: 0.40, blue: 0.93)
            case .dictionary: Color(red: 0.93, green: 0.45, blue: 0.20)
            case .snippets: Color(red: 0.20, green: 0.66, blue: 0.62)
            case .dictation: Color(red: 0.93, green: 0.36, blue: 0.36)
            case .models: Color(red: 0.36, green: 0.42, blue: 0.95)
            case .skills: Color(red: 0.96, green: 0.58, blue: 0.16)
            case .store: Color(red: 0.36, green: 0.40, blue: 0.98)
            case .privacy: Color(red: 0.16, green: 0.62, blue: 0.95)
            case .shortcuts: Color(red: 0.40, green: 0.42, blue: 0.95)
            case .about: Color(red: 0.06, green: 0.70, blue: 0.50)
            }
        }
    }

    var body: some View {
        HStack(spacing: 0) {
            Sidebar(page: $page, model: model, voice: voice)
                .frame(width: 216)
            Rectangle().fill(.black.opacity(0.45)).frame(width: 1)
            Detail(page: page, model: model, voice: voice, hub: hub,
                   back: trail.index > 0 ? { go(-1) } : nil,
                   forward: trail.index < trail.pages.count - 1 ? { go(1) } : nil)
        }
        .onChange(of: page) { _, p in
            guard trail.pages[safe: trail.index] != p else { return }
            trail.pages = Array(trail.pages.prefix(trail.index + 1)) + [p]
            trail.index = trail.pages.count - 1
        }
        .onAppear { if trail.pages.isEmpty { trail = Trail(pages: [page], index: 0) } }
        .background {
            ZStack {
                if !snapshot { VisualEffect(material: .hudWindow) }
                Color.black.opacity(0.28)        // darker than stock HUD glass
            }
            .ignoresSafeArea()
        }
        .overlay(alignment: .bottom) { Toast(message: model.message).padding(.bottom, 18) }
        .environment(\.colorScheme, .dark)
        .tint(Glass.accent)
        .frame(minWidth: 760, minHeight: 520)
    }
}

// MARK: sidebar

private struct Sidebar: View {
    @Binding var page: SettingsView.Page
    let model: SettingsModel
    let voice: VoiceSettings
    @Environment(\.settingsSnapshot) private var snapshot

    @State private var query = ""

    /// Pages whose name or description has what you typed.
    private var shown: [SettingsView.Page] {
        let q = query.trimmingCharacters(in: .whitespaces)
        return q.isEmpty ? SettingsView.Page.allCases
            : SettingsView.Page.allCases.filter { $0.title.localizedCaseInsensitiveContains(q) || $0.subtitle.localizedCaseInsensitiveContains(q) }
    }

    private var pages: some View {
        VStack(alignment: .leading, spacing: 1) {
            ForEach(shown) { p in
                if query.isEmpty, let section = p.section, p == SettingsView.Page.allCases.first(where: { $0.section == section }) {
                    Text(section)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Glass.faint)
                        .padding(.leading, 10)
                        .padding(.top, 10)
                        .padding(.bottom, 2)
                }
                SidebarItem(title: p.title, symbol: p.symbol, color: p.color, selected: page == p) {
                    page = p
                }
            }
        }
        .padding(.horizontal, 10)
        .padding(.bottom, 8)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Spacer().frame(height: 50)                     // traffic lights
            HStack(spacing: 10) {
                BlobView(size: 30, state: voice.paused ? .sleep : .idle)
                    .frame(width: 34, height: 34)
                VStack(alignment: .leading, spacing: 1) {
                    Text(HomeWidget.firstName == "there" ? "Autm" : HomeWidget.firstName)
                        .font(.system(size: 17, weight: .bold))
                        .tracking(-0.5)
                        .foregroundStyle(.white)
                    Text(status)
                        .font(.system(size: 11, weight: .medium))
                        .tracking(-0.05)
                        .foregroundStyle(Glass.muted)
                        .lineLimit(1)
                }
            }
            .padding(.horizontal, 14)
            .padding(.bottom, 14)

            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.faint)
                TextField("Search settings", text: $query)
                    .textFieldStyle(.plain)
                    .font(.system(size: 12.5))
                    .onSubmit { if let first = shown.first { page = first } }
            }
            .padding(.horizontal, 10).frame(height: 28)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(.white.opacity(0.07)))
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(.white.opacity(0.08), lineWidth: 1))
            .padding(.horizontal, 12)
            .padding(.bottom, 10)

            // the pages scroll when the window is shorter than the list (header and footer stay put);
            // without this the column overflows and gets centred, pushing the header under the traffic lights
            Group {
                if snapshot {                                  // ImageRenderer can't draw scroll views
                    pages.frame(minHeight: 0, maxHeight: .infinity, alignment: .top).clipped()
                } else {
                    ScrollView(.vertical, showsIndicators: false) { pages }
                        .scrollBounceBehavior(.basedOnSize)
                }
            }
            .mask(LinearGradient(stops: [.init(color: .black, location: 0.94), .init(color: .clear, location: 1)],
                                 startPoint: .top, endPoint: .bottom))   // fades out where it scrolls under the footer

            Spacer(minLength: 6)
            Text("Everything runs on this Mac")
                .font(.system(size: 11, weight: .medium))
                .tracking(-0.05)
                .foregroundStyle(Glass.faint)
                .padding(.horizontal, 18)
                .padding(.bottom, 16)
        }
        .frame(maxHeight: .infinity, alignment: .top)
        .background {
            ZStack(alignment: .bottom) {
                Color.white.opacity(0.035)
                AuroraGradient(intensity: 0.55)          // a faint glow rising from the bottom
                    .frame(height: 220)
                    .opacity(0.45)
                    .mask(LinearGradient(colors: [.clear, .black], startPoint: .top, endPoint: .bottom))
                    .blendMode(.plusLighter)
            }
            .ignoresSafeArea()
        }
    }

    private var status: String {
        if voice.paused { return "Listening paused" }
        guard let laya = model.info?.models.first(where: { $0.name == "Laya" }) else { return "Starting…" }
        return laya.loaded ? "Ready" : "Getting ready…"
    }
}

// MARK: detail

private struct Detail: View {
    let page: SettingsView.Page
    @Bindable var model: SettingsModel
    @Bindable var voice: VoiceSettings
    @Bindable var hub: HubSettings
    var back: (() -> Void)? = nil
    var forward: (() -> Void)? = nil
    @Environment(\.settingsSnapshot) private var snapshot

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 12) {
                HStack(spacing: 0) {
                    navButton("chevron.left", back).help("Back")
                    Rectangle().fill(.white.opacity(0.12)).frame(width: 1, height: 14)
                    navButton("chevron.right", forward).help("Forward")
                }
                .background(Capsule().fill(.white.opacity(0.07)))
                .overlay(Capsule().strokeBorder(.white.opacity(0.08), lineWidth: 1))
                VStack(alignment: .leading, spacing: 3) {
                    Text(page.title)
                        .font(.system(size: 22, weight: .bold))
                        .tracking(-0.7)
                        .foregroundStyle(.white)
                    Text(page.subtitle)
                        .font(.system(size: 12.5))
                        .tracking(-0.1)
                        .foregroundStyle(Glass.muted)
                }
                Spacer()
                Button("Quit Autm") { NSApp.terminate(nil) }
                    .buttonStyle(.rich(.zinc, size: .small))
            }
            .padding(.horizontal, 28)
            .padding(.top, 22)
            .padding(.bottom, 16)

            scroller {
                VStack(alignment: .leading, spacing: 24) {
                    switch page {
                    case .general: GeneralPage(model: model)
                    case .appearance: AppearancePage()
                    case .shelf: ShelfPage()
                    case .sound: SoundPage()
                    case .notch: NotchPage(hub: hub)
                    case .nowPlaying: NowPlayingPage(hub: hub)
                    case .calendar: CalendarPage(hub: hub)
                    case .weather: WeatherPage(hub: hub)
                    case .usage: UsagePage(hub: hub)
                    case .voice: VoicePage(voice: voice, model: model)
                    case .dictionary: DictionaryPage(voice: voice)
                    case .snippets: SnippetsPage()
                    case .notifications: NotificationsPage()
                    case .dictation: DictationPage()
                    case .models: ModelsPage(model: model)
                    case .skills: SkillsPage(model: model)
                    case .store: SkillStorePage(model: model)
                    case .privacy: PrivacyPage(model: model)
                    case .shortcuts: ShortcutsPage()
                    case .about: AboutPage(model: model)
                    }
                }
                .padding(.horizontal, 28)
                .padding(.top, 4)
                .padding(.bottom, 64)
                .id(page)
                .transition(.opacity.combined(with: .offset(y: 6)))
            }
            .animation(.easeOut(duration: 0.22), value: page)
        }
        .background(Color.black.opacity(0.22))
    }

    private func navButton(_ symbol: String, _ action: (() -> Void)?) -> some View {
        Button { action?() } label: {
            Image(systemName: symbol).font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.white.opacity(action == nil ? 0.25 : 0.85))
                .frame(width: 30, height: 28)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(action == nil)
    }

    /// ScrollView, except in snapshots (ImageRenderer can't draw scroll views).
    @ViewBuilder private func scroller<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        if snapshot {
            content().frame(maxHeight: .infinity, alignment: .top).clipped()
        } else {
            ScrollView { content() }.scrollIndicators(.never)
        }
    }
}

extension EnvironmentValues {
    /// Rendering offscreen for a design snapshot: skip AppKit-backed views.
    @Entry var settingsSnapshot = false
}

// MARK: pages

private struct GeneralPage: View {
    @Bindable var model: SettingsModel

    var body: some View {
        GlassSection(title: "Startup") {
            GlassRow(title: "Launch at login", detail: "Autm starts quietly in the menu bar and notch") {
                Toggle("", isOn: Binding(get: { model.launchAtLogin }, set: { model.setLaunchAtLogin($0) }))
                    .toggleStyle(GlassToggleStyle())
            }
        }
        GlassSection(title: "Data") {
            GlassRow(title: "Data folder",
                     detail: (model.info?.dataDir).map { ($0 as NSString).abbreviatingWithTildeInPath }
                         ?? "~/Library/Application Support/Autm") {
                Button("Open") { model.openDataFolder() }.buttonStyle(.rich(.zinc, size: .small))
            }
        }
    }
}

private struct NotchPage: View {
    @Bindable var hub: HubSettings
    @AppStorage(MediaKeys.enabledKey) private var hudInNotch = true

    var body: some View {
        GlassSection(title: "Tabs", footer: "Hover the notch to open it. Home is always there; Tasks holds to-dos and reminders. The arrow moves a tab earlier in the bar (Settings › Appearance › Tabs for Home · Shelf · Music · Grid).") {
            let ordered = hub.tabOrder.filter { WidgetID.tabs.contains($0) && $0 != .home }
            ForEach(Array((ordered + WidgetID.tabs.filter { $0 != .home && !ordered.contains($0) }).enumerated()), id: \.element) { i, tab in
                if i > 0 { RowDivider() }
                GlassRow(title: tab.title, symbol: tab.symbol) {
                    if i > 0 {
                        Button { withAnimation(.snappy) { hub.moveUp(tab) } } label: {
                            Image(systemName: "arrow.up").font(.system(size: 11, weight: .bold)).foregroundStyle(Glass.muted)
                                .frame(width: 26, height: 26).background(Circle().fill(.white.opacity(0.06)))
                        }
                        .buttonStyle(.plain).help("Move earlier")
                    }
                    Toggle("", isOn: Binding(get: { !hub.hiddenTabs.contains(tab) },
                                             set: { on in
                                                 if on { hub.hiddenTabs.remove(tab) } else { hub.hiddenTabs.insert(tab) }
                                             }))
                        .toggleStyle(GlassToggleStyle())
                }
            }
        }
        GlassSection(title: "Volume & brightness", footer: "The volume and brightness keys show their level in the notch instead of the macOS overlay. Outputs macOS controls itself (HDMI, some USB) keep the overlay.") {
            GlassRow(title: "Show in the notch", symbol: "speaker.wave.2.fill") {
                Toggle("", isOn: $hudInNotch).toggleStyle(GlassToggleStyle())
            }
        }
        GlassSection(title: "Closed notch") {
            GlassRow(title: "Live activities",
                     detail: "Album art and an equalizer while music plays, running timers, meetings about to start, charging") {
                Toggle("", isOn: $hub.liveActivities).toggleStyle(GlassToggleStyle())
            }
        }

    }
}

private struct NowPlayingPage: View {
    @Bindable var hub: HubSettings

    var body: some View {
        GlassSection(title: "Player", footer: "Works with Spotify and Music. Autm never opens a player that's closed.") {
            GlassRow(title: "Color the player with the album art", symbol: "paintpalette") {
                Toggle("", isOn: $hub.artworkTint).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Album art and equalizer in the closed notch", symbol: "waveform") {
                Toggle("", isOn: $hub.liveActivities).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Synced lyrics", detail: "From LRCLIB, an open lyrics library. Sends only the song's title, artist and length",
                     symbol: "quote.bubble") {
                Toggle("", isOn: $hub.lyrics).toggleStyle(GlassToggleStyle())
            }
        }
        GlassSection(title: "Lock screen", footer: "While your Mac is locked: the song with its art and controls, a running timer, and the notch's live activities. Nothing else of yours shows.") {
            GlassRow(title: "Show on the lock screen", detail: "Play, pause and skip without unlocking", symbol: "lock.fill") {
                Toggle("", isOn: $hub.lockScreen).toggleStyle(GlassToggleStyle())
            }
        }
    }
}

private struct CalendarPage: View {
    @Bindable var hub: HubSettings

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Show a meeting in the closed notch")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Glass.muted)
                .padding(.leading, 4)
            OptionCards(selection: $hub.meetingLead, options: [
                .init(value: 5, title: "5 min before", symbol: "clock"),
                .init(value: 10, title: "10 min before", symbol: "clock.badge"),
                .init(value: 15, title: "15 min before", symbol: "clock.arrow.circlepath"),
            ])
        }
        GlassSection(title: "Access", footer: "Autm adds events only when you ask, and asks first if it had to guess the time. It deletes one only when you ask, and always shows you which first.") {
            GlassRow(title: "Calendar", detail: Self.status(.event), symbol: "calendar")
            RowDivider()
            GlassRow(title: "Reminders", detail: Self.status(.reminder), symbol: "checklist")
        }
    }

    static func status(_ type: EKEntityType) -> String {
        switch EKEventStore.authorizationStatus(for: type) {
        case .fullAccess: "Allowed"
        case .notDetermined: "Asked the first time you open it in the notch"
        default: "Off. Turn it on in System Settings › Privacy & Security"
        }
    }
}

private struct WeatherPage: View {
    @Bindable var hub: HubSettings
    @Environment(\.settingsSnapshot) private var snapshot

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Units")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Glass.muted)
                .padding(.leading, 4)
            OptionCards(selection: $hub.fahrenheit, options: [
                .init(value: false, title: "Celsius", symbol: "thermometer.medium", glyph: "°C"),
                .init(value: true, title: "Fahrenheit", symbol: "thermometer.medium", glyph: "°F"),
            ])
        }
        GlassSection(title: "Place", footer: "Forecasts come from Open-Meteo. Only the city or rough location is sent.") {
            GlassRow(title: "City", detail: "Leave empty to use this Mac’s location", symbol: "mappin.and.ellipse") {
                if snapshot {
                    RowValue(text: hub.weatherCity.isEmpty ? "My location" : hub.weatherCity)
                } else {
                    TextField("My location", text: $hub.weatherCity)
                        .textFieldStyle(.plain)
                        .multilineTextAlignment(.trailing)
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(Glass.text)
                        .frame(width: 160)
                }
            }
        }
    }
}

/// The live orb next to one swatch per palette. The choice is saved right away and
/// every orb (notch included) follows it; the preview lights up when you pick a new one.
struct MascotPicker: View {
    @AppStorage(AgentStyle.storageKey) private var chosen = AgentStyle.default.name
    @State private var cheer = 0                       // > 0 while the preview is happy

    var body: some View {
        HStack(spacing: 20) {
            BlobView(size: 96, state: cheer > 0 ? .happy : .idle)
                .frame(width: 112, height: 112)
                .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(.black.opacity(0.4)))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .strokeBorder(.white.opacity(0.08), lineWidth: 1))
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Orb color")
                        .font(.system(size: 13.5, weight: .medium))
                        .tracking(-0.2)
                        .foregroundStyle(Glass.text)
                    Text(AgentStyle.named(chosen).title)
                        .font(.system(size: 11.5))
                        .tracking(-0.05)
                        .foregroundStyle(Glass.muted)
                }
                LazyVGrid(columns: Array(repeating: GridItem(.fixed(44), spacing: 10), count: 4),
                          alignment: .leading, spacing: 10) {
                    ForEach(AgentStyle.all) { style in
                        MascotSwatch(style: style, selected: style.name == chosen) { pick(style) }
                    }
                }
            }
            Spacer(minLength: 0)
        }
        .padding(16)
    }

    private func pick(_ style: AgentStyle) {
        guard style.name != chosen else { return }
        chosen = style.name
        cheer += 1
        Task {
            try? await Task.sleep(for: .seconds(1.6))
            cheer -= 1
        }
    }
}

/// A settings row with the service's own logo.
private struct BrandRow: View {
    let id: String
    let title: String
    let detail: String

    var body: some View {
        HStack(spacing: 12) {
            BrandMark(id: id).frame(width: 18, height: 18)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13.5, weight: .medium)).tracking(-0.2).foregroundStyle(Glass.text)
                Text(detail).font(.system(size: 11.5)).foregroundStyle(Glass.muted)
            }
            Spacer(minLength: 12)
        }
        .padding(.horizontal, 16).padding(.vertical, 10).frame(minHeight: 46)
    }
}

private struct UsagePage: View {
    @Bindable var hub: HubSettings

    var body: some View {
        GlassSection(title: "On this Mac", footer: "Tokens come from each tool's own logs on this Mac. Dollar amounts are estimates at API list prices; subscription plans aren't billed per token.") {
            BrandRow(id: "claude", title: "Claude Code", detail: "~/.claude/projects")
            RowDivider()
            BrandRow(id: "codex", title: "Codex", detail: "~/.codex/sessions, including its plan limits")
            RowDivider()
            BrandRow(id: "copilot", title: "Copilot", detail: "Copilot CLI, ~/.copilot (premium requests come from the cloud)")
        }
        GlassSection(title: "Cloud", footer: "Uses the sign-in Claude Code (keychain) and the GitHub CLI already saved, only to read your own plan limits. macOS asks before Autm can read the keychain item. Off by default.") {
            GlassRow(title: "Plan limits from the cloud",
                     detail: "Claude’s 5-hour and weekly limits, Copilot’s premium requests", symbol: "icloud") {
                Toggle("", isOn: $hub.cloudUsage).toggleStyle(GlassToggleStyle())
            }
        }
    }
}

/// One palette: the orb in it, ringed in its color when selected.
private struct MascotSwatch: View {
    let style: AgentStyle
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            BlobView(style: style, size: 40, paused: true)
                .frame(width: 44, height: 44)
                .background(Circle().fill(.white.opacity(hovering ? 0.12 : 0.05)))
                .clipShape(Circle())
                .overlay(Circle().strokeBorder(selected ? style.face : .white.opacity(0.1), lineWidth: selected ? 2.5 : 1))
                .scaleEffect(hovering && !selected ? 1.06 : 1)
                .animation(.spring(response: 0.25, dampingFraction: 0.7), value: hovering)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(style.title)
        .accessibilityLabel("\(style.title) orb")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

private struct VoicePage: View {
    @Bindable var voice: VoiceSettings
    let model: SettingsModel

    var body: some View {
        GlassSection(title: "Listening",
                     footer: "Speech is recognized on this Mac. Audio is never saved or sent anywhere.") {
            GlassRow(title: "Listen for “Hey Autm”", detail: "Shows the orange mic indicator while it listens") {
                Toggle("", isOn: $voice.wakeWordEnabled).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Lower other audio while listening",
                     detail: "Music and videos dim while you talk, then come back") {
                Toggle("", isOn: $voice.duckAudio).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Pause all listening", detail: "No wake word and no ⌥Space until you resume") {
                Toggle("", isOn: $voice.paused).toggleStyle(GlassToggleStyle())
            }
        }
        HearingSection(voice: voice, model: model)
        TalkBackSections(voice: voice, model: model)
        GlassSection(title: "Answering by voice") {
            GlassRow(title: "Approve or deny out loud",
                     detail: "When Autm asks before a risky step, say “approve” or “no”. No wake word needed")
        }
    }
}

private struct ModelsPage: View {
    @Bindable var model: SettingsModel
    @State private var confirmRemove = false

    @Bindable private var choices = ModelSettings.shared

    var body: some View {
        ProviderSection(title: "Writing & chat",
                        footer: "Writes replies, answers, scripts, sheets and docs, and fills in tool details. A cloud model gets your request and recent chat; if it can't be reached, Gemma on this Mac answers.",
                        area: "writer", choice: $choices.writer, model: model)
        ProviderSection(title: "Seeing the screen",
                        footer: "Understands a screenshot of the window in front when you ask about it. A cloud model gets that screenshot and its text.",
                        area: "eyes", choice: $choices.eyes, model: model)
        GlassSection(title: "On this Mac", footer: "Reflex always runs here: it decides which tool or button, and every approval stays on this Mac.") {
            if let models = model.info?.models {
                ForEach(Array(models.enumerated()), id: \.element.repo) { i, m in
                    if i > 0 { RowDivider() }
                    GlassRow(title: ModelName.display(m.name),
                             detail: m.name == "Laya" ? "Decides and acts: which tool, what to click. Always loaded"
                                : "Writes, answers and reads your screen. Loads when needed",
                             symbol: m.name == "Laya" ? "bolt.fill" : "sparkles") {
                        HStack(spacing: 8) {
                            RowValue(text: m.sizeBytes > 0
                                     ? ByteCountFormatter.string(fromByteCount: Int64(m.sizeBytes), countStyle: .file)
                                     : "Not downloaded")
                            // Laya is always meant to be loaded, so "not loaded" means it's still starting
                            StatusChip(text: m.loaded ? "In memory" : m.name == "Laya" ? "Loading…" : "Idle",
                                       color: m.loaded ? Glass.accent : m.name == "Laya" ? .orange : Glass.faint,
                                       dot: true)
                        }
                    }
                }
            } else {
                GlassRow(title: "Checking models…") { ProgressView().controlSize(.small) }
            }
        }

        GlassSection(title: "Training",
                     footer: "Every time Autm practices, it keeps the new version only if it got better.") {
            GlassRow(title: "Reflex version in use") {
                StatusChip(text: model.info?.trainingVersion ?? "Original", color: Glass.text)
            }
            RowDivider()
            GlassRow(title: "Roll back", detail: model.info?.trainingVersions.isEmpty == false
                     ? "Trained so far: \(model.info!.trainingVersions.joined(separator: ", "))" : "Nothing trained yet") {
                Button("Roll back") { model.perform(.rollbackTraining) }
                    .buttonStyle(.rich(.zinc, size: .small))
                    .disabled(model.info?.trainingVersion == nil || model.busy)
            }
        }

        GlassSection(title: "Storage") {
            GlassRow(title: "Remove Mind’s download", detail: "Frees disk space. It downloads again when needed") {
                Button("Remove…") { confirmRemove = true }
                    .buttonStyle(.rich(.rose, size: .small))
                    .disabled((model.info?.models.first { $0.name == "Gemma" }?.sizeBytes ?? 0) == 0 || model.busy)
            }
        }
        .alert("Remove Mind’s download?", isPresented: $confirmRemove) {
            Button("Remove", role: .destructive) { model.perform(.removeGemma) }
            Button("Cancel", role: .cancel) {}
        }
    }
}

private struct SkillsPage: View {
    @Bindable var model: SettingsModel
    @State private var deleting: String?

    var body: some View {
        let skills = model.info?.skills ?? []
        AutopilotSection(model: model)
        GlassSection(title: "Practice", footer: "Practicing trains Reflex on what you taught. It takes a few minutes and uses memory, so by default it only runs when you ask.") {
            GlassRow(title: "Practice right after teaching", detail: "Off: only when you press Practice now or say “practice”",
                     symbol: "graduationcap") {
                Toggle("", isOn: Binding(get: { model.info?.autoPractice ?? false },
                                         set: { model.perform(.setAutoPractice, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Practice now", detail: "Uses what you taught and your corrections") {
                Button("Practice now") { model.perform(.practice) }
                    .buttonStyle(.rich(.zinc, size: .small))
                    .disabled(model.busy)
            }
        }
        if model.info == nil {
            GlassSection(title: "Taught") { WaitingRow() }
        } else if skills.isEmpty {
            VStack(spacing: 14) {
                BlobView(size: 56, state: .idle)
                    .frame(width: 64, height: 64)
                Text("No skills yet")
                    .font(.system(size: 15, weight: .semibold))
                    .tracking(-0.3)
                    .foregroundStyle(Glass.text)
                Text("Say “Hey Autm, learn this”, do it once while Autm watches, then say “done”.")
                    .font(.system(size: 12.5))
                    .tracking(-0.1)
                    .foregroundStyle(Glass.muted)
                    .multilineTextAlignment(.center)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 36)
            .padding(.horizontal, 24)
            .glassCard()
        } else {
            GlassSection(title: "\(skills.count) taught",
                         footer: "Deleting a skill also deletes its training examples.") {
                ForEach(Array(skills.enumerated()), id: \.element.name) { i, s in
                    if i > 0 { RowDivider() }
                    HStack(alignment: .top, spacing: 12) {
                        SymbolTile(symbol: "sparkles", color: SettingsView.Page.skills.color, size: 28)
                        VStack(alignment: .leading, spacing: 4) {
                            Text(s.name)
                                .font(.system(size: 13.5, weight: .semibold))
                                .tracking(-0.2)
                                .foregroundStyle(Glass.text)
                            Text(s.description)
                                .font(.system(size: 12))
                                .foregroundStyle(Glass.muted)
                            HStack(spacing: 6) {
                                ForEach(s.triggers.prefix(2), id: \.self) { StatusChip(text: "“\($0)”") }
                            }
                            .padding(.top, 2)
                        }
                        Spacer()
                        Button { deleting = s.name } label: { Image(systemName: "trash") }
                            .buttonStyle(.rich(.zinc, size: .small))
                            .help("Delete this skill")
                    }
                    .padding(14)
                }
            }
        }
        Color.clear.frame(height: 0)
            .alert("Delete “\(deleting ?? "")”?", isPresented: Binding(get: { deleting != nil },
                                                                       set: { if !$0 { deleting = nil } })) {
                Button("Delete", role: .destructive) {
                    if let name = deleting { model.perform(.deleteSkill, name: name) }
                }
                Button("Cancel", role: .cancel) {}
            }
    }
}

private struct PrivacyPage: View {
    @Bindable var model: SettingsModel
    @State private var confirmForget = false
    @State private var confirmClear = false

    var body: some View {
        GlassSection(title: "Decision log",
                     footer: "Which element Autm picked at each step and whether it worked, so “practice” can learn from your corrections. What you type is never recorded, and secrets are masked.") {
            GlassRow(title: "Keep a decision log") {
                Toggle("", isOn: Binding(get: { model.info?.decisionLog ?? true },
                                         set: { model.perform(.setDecisionLog, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Decisions recorded") {
                if let n = model.info?.decisionCount { RowValue(text: "\(n)") } else { ProgressView().controlSize(.small) }
            }
            RowDivider()
            GlassRow(title: "Clear the log") {
                Button("Clear…") { confirmClear = true }
                    .buttonStyle(.rich(.zinc, size: .small))
                    .disabled((model.info?.decisionCount ?? 0) == 0 || model.busy)
            }
        }

        MemorySection(model: model)

        GlassSection(title: "Start over",
                     footer: "Everything Autm keeps is in its data folder, readable only by you. Nothing is uploaded.") {
            GlassRow(title: "Forget everything learned",
                     detail: "Deletes taught skills and training. Reflex goes back to its original version") {
                Button("Forget…") { confirmForget = true }
                    .buttonStyle(.rich(.rose, size: .small))
                    .disabled(model.info == nil || model.busy)
            }
        }
        .alert("Clear the decision log?", isPresented: $confirmClear) {
            Button("Clear", role: .destructive) { model.perform(.clearDecisions) }
            Button("Cancel", role: .cancel) {}
        }
        .alert("Forget every taught skill and all training?", isPresented: $confirmForget) {
            Button("Forget everything", role: .destructive) { model.perform(.forgetLearning) }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This can’t be undone.")
        }
    }
}

private struct ShortcutsPage: View {
    @Bindable private var hotkeys = HotkeySettings.shared

    var body: some View {
        GlassSection(title: "Anywhere", footer: "Click a shortcut and press new keys. Esc cancels, Delete removes it.") {
            ForEach(Array(ShortcutAction.allCases.enumerated()), id: \.element) { i, action in
                if i > 0 { RowDivider() }
                GlassRow(title: action.title, detail: action.detail) {
                    ShortcutRecorder(action: action, settings: hotkeys)
                }
            }
            RowDivider()
            GlassRow(title: "Restore the defaults", detail: "⌥Space talk, ⌥Esc stop, ⌥⇧Esc stop everything, ⌥⇧Space notch") {
                Button("Restore") { hotkeys.reset() }
                    .buttonStyle(.rich(.zinc, size: .small))
            }
        }
        GlassSection(title: "Say it", footer: "Prefix with “Hey Autm” when the wake word is on, or hold your Talk shortcut.") {
            GlassRow(title: "“stop” · “stop everything”", detail: "Same as the keys above")
            RowDivider()
            GlassRow(title: "“learn this” … “done”", detail: "Teach a skill by doing it once")
            RowDivider()
            GlassRow(title: "“practice” · “roll back the training”", detail: "Train Reflex on your corrections, or undo that")
        }
    }
}

private struct AboutPage: View {
    @Bindable var model: SettingsModel

    var body: some View {
        VStack(spacing: 12) {
            BlobView(size: 76, state: .happy)
                .frame(width: 84, height: 84)
            Text("Autm")
                .font(.system(size: 26, weight: .bold))
                .tracking(-0.9)
                .foregroundStyle(.white)
            HStack(spacing: 6) {
                StatusChip(text: "Version \(SettingsModel.version)", color: Glass.text)
                StatusChip(text: "Build \(SettingsModel.shortSHA)", color: Glass.text)
            }
            Text("An on-device agent in your notch.\nSpeech, Reflex and Mind all run on this Mac.")
                .font(.system(size: 12.5))
                .tracking(-0.1)
                .foregroundStyle(Glass.muted)
                .multilineTextAlignment(.center)
                .padding(.top, 4)
            if SettingsModel.buildSHA != "dev",
               let url = URL(string: "https://github.com/Subham12R/autm-main/releases/tag/build-\(SettingsModel.shortSHA)") {
                Button("View this build on GitHub") { NSWorkspace.shared.open(url) }
                    .buttonStyle(.rich(.light, size: .small))
                    .padding(.top, 6)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 32)
        .glassCard()
    }
}

// MARK: toast

private struct Toast: View {
    let message: String?

    var body: some View {
        ZStack {
            if let message {
                HStack(spacing: 8) {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(Glass.accent)
                    Text(message)
                        .font(.system(size: 12.5, weight: .medium))
                        .tracking(-0.15)
                        .foregroundStyle(Glass.text)
                }
                .padding(.horizontal, 14)
                .frame(height: 34)
                .background(Capsule().fill(.ultraThinMaterial))
                .overlay(Capsule().strokeBorder(LinearGradient(colors: [.white.opacity(0.25), .white.opacity(0.05)],
                                                               startPoint: .top, endPoint: .bottom), lineWidth: 1))
                .shadow(color: .black.opacity(0.4), radius: 12, y: 6)
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .animation(.spring(response: 0.35, dampingFraction: 0.8), value: message)
    }
}


/// The models by what they do, not their model names (Laya, Gemma stay internal).
enum ModelName {
    static func display(_ name: String) -> String {
        switch name {
        case "Laya": "Reflex"
        case "Gemma": "Mind"
        default: name
        }
    }
}

extension Array {
    subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil }
}

/// Settings › Privacy › Memory: what Autm remembers about past tasks, one row each; forget one or all.
private struct MemorySection: View {
    @Bindable var model: SettingsModel
    @State private var confirmWipe = false
    @State private var showAll = false

    var body: some View {
        let items = model.info?.memory ?? []
        let shown = showAll ? items : Array(items.prefix(6))
        GlassSection(title: "Memory",
                     footer: "What worked, what didn't and why, so the same request goes better next time. Kept on this Mac, faded after a few weeks, secrets masked.") {
            GlassRow(title: "Remember past tasks") {
                Toggle("", isOn: Binding(get: { model.info?.memoryOn ?? true }, set: { model.perform(.setMemory, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
                    .disabled(model.info == nil)
            }
            if model.info == nil {
                RowDivider()
                WaitingRow()
            } else if items.isEmpty {
                RowDivider()
                GlassRow(title: "Nothing remembered yet", detail: "Finished tasks show up here, with what worked",
                         symbol: "tray") { EmptyView() }
                    .transition(.opacity)
            }
            ForEach(shown, id: \.id) { item in
                RowDivider()
                GlassRow(title: item.task, detail: Self.detail(item), symbol: Self.symbol(item)) {
                    Button { model.perform(.forgetMemory, name: item.id) } label: { Image(systemName: "xmark") }
                        .buttonStyle(.rich(.zinc, size: .small))
                        .disabled(model.busy)
                        .help("Forget this")
                }
                .transition(.opacity.combined(with: .move(edge: .top)))
            }
            if items.count > 6 {
                RowDivider()
                GlassRow(title: showAll ? "Show fewer" : "Show all \(items.count)") {
                    Button(showAll ? "Less" : "More") { withAnimation(Theme.textSwap) { showAll.toggle() } }
                        .buttonStyle(.rich(.zinc, size: .small))
                }
            }
            RowDivider()
            GlassRow(title: "Forget everything remembered") {
                Button("Wipe…") { confirmWipe = true }
                    .buttonStyle(.rich(.rose, size: .small))
                    .disabled(items.isEmpty || model.busy)
            }
        }
        .animation(Theme.textSwap, value: items.map(\.id))
        .alert("Wipe Autm's memory?", isPresented: $confirmWipe) {
            Button("Wipe", role: .destructive) { model.perform(.wipeMemory) }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Past outcomes, lessons and shortcuts are deleted. Taught skills stay.")
        }
    }

    static func detail(_ m: MemoryItem) -> String {
        let n = (m.count ?? 1) > 1 ? " · \(m.count ?? 1)×" : ""
        switch m.kind {
        case "reflection": return "Lesson: \(m.summary ?? "")"
        case "shortcut": return "Shortcut: \(m.summary ?? "")"
        case "summary": return m.summary ?? ""
        default: return ((m.ok ?? false) ? "Worked" : "Failed") + (m.tool.map { " · \($0)" } ?? "") + n
        }
    }

    static func symbol(_ m: MemoryItem) -> String {
        switch m.kind {
        case "reflection": return "lightbulb"
        case "shortcut": return "bolt"
        case "summary": return "archivebox"
        default: return (m.ok ?? false) ? "checkmark.circle" : "xmark.circle"
        }
    }
}
