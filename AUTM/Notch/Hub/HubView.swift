import SwiftUI

/// The open notch when nothing is running: a title row level with the hardware notch,
/// one widget, and the tab bar along the bottom.
struct HubView: View {
    let state: NotchState
    let hub: HubModel
    /// Clear of the flared top corners of the notch shape.
    static let inset = Theme.hubRadii.top + 16

    var body: some View {
        VStack(spacing: 0) {
            header
                .frame(height: max(state.collapsedSize.height, 30))
            if state.hubShown, let task = state.task {
                LayaLine(state: state, task: task)
                    .padding(.horizontal, Self.inset)
                    .padding(.top, 4)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
            if ScreenRecorder.shared.isActive {
                RecordingBar(recorder: ScreenRecorder.shared)
                    .padding(.horizontal, Self.inset)
                    .padding(.top, 4)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
            widget
                .id(state.tab)
                .transition(.opacity.combined(with: .scale(scale: 0.98)))
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.horizontal, Self.inset)
                .padding(.top, 8)
                .padding(.bottom, 6)
            if !reading && Appearance.shared.tabBar == .inline {
                HubTabBar(tabs: hub.settings.tabs, selected: state.tab) { select($0) }
                    .padding(.bottom, 10)
                    .transition(.opacity.combined(with: .move(edge: .bottom)))
            }
        }
        .frame(width: Theme.hubSize.width, height: state.hubHeight)
        .onChange(of: reading, initial: true) { _, r in state.capsuleHidden = r }
        .animation(Theme.textSwap, value: state.tab)
        .animation(.smooth(duration: 0.3), value: reading)
        .animation(Theme.textSwap, value: state.task?.label)
        .environment(\.colorScheme, .dark)
        .onAppear { hub.activate(state.tab) }
    }

    /// Teleprompter running: all of the height goes to the script.
    private var reading: Bool { state.tab == .prompter && hub.prompter.mode == .running }

    private func select(_ tab: WidgetID) {
        guard tab != state.tab else { return }
        state.editingHome = false
        state.tab = tab
        hub.activate(tab)
    }

    // Title in the left wing, pin + settings in the right one; the hardware notch sits between.
    private var header: some View {
        HStack(spacing: 4) {
            Text(state.tab.title)
                .font(.system(size: 14, weight: .semibold))
                .tracking(-0.25)
                .foregroundStyle(Glass.text)
                .id(state.tab)
                .transition(.opacity)
            Spacer()
            if state.tab == .home && !state.editingHome {
                HubIconButton(symbol: "square.and.pencil", size: 11.5) { state.editingHome = true }
                    .help("Choose the cards on Home")
            }
            HubIconButton(symbol: "gearshape", size: 11.5) { hub.openSettings?() }
                .help("Settings")
            HubIconButton(symbol: state.hubPinned ? "pin.fill" : "pin", size: 11.5, filled: state.hubPinned) {
                state.hubPinned.toggle()
            }
            .help(state.hubPinned ? "Unpin" : "Keep open")
        }
        .padding(.leading, Self.inset)
        .padding(.trailing, Self.inset - 8)          // icon buttons carry their own padding
    }

    @ViewBuilder private var widget: some View {
        switch state.tab {
        case .home: HomeCanvas(state: state, hub: hub)
        case .ask: AskWidget(state: state, hub: hub)
        case .skills: SkillsWidget(hub: hub)
        case .prompter:
            PrompterWidget(store: hub.prompter, write: { hub.writeScript(about: $0, minutes: $1) },
                           canWrite: hub.canSendTasks)
        case .music: MusicWidget(store: hub.music, settings: hub.settings, output: hub.output)
        case .weather: WeatherWidget(store: hub.weather, settings: hub.settings)
        case .calendar: CalendarWidget(store: hub.calendar)
        case .todos, .reminders: TasksWidget(todos: hub.todos, calendar: hub.calendar)
        case .system: SystemWidget(store: hub.system)
        case .usage: UsageWidget(store: hub.usage, settings: hub.settings)
        case .screentime: ScreenTimeWidget(store: hub.screenTime)
        case .coding: CodingWidget(store: hub.coding, usage: hub.usage)
        case .batteries: BatteriesWidget(store: hub.system)
        case .timers: TimersWidget(store: hub.timers)
        case .shelf: ShelfWidget(shelf: hub.shelf, clipboard: hub.clipboard, actions: hub.shelfActions)
        case .mirror: MirrorWidget()
        case .notices: NoticesWidget(center: hub.notices)
        case .grid: GridWidget(tabs: hub.settings.gridTabs) { select($0) }
        case .clipboard: ClipboardWidget(store: hub.clipboard)
        case .mixer: MixerWidget(store: hub.mixer)
        }
    }
}

/// Laya's answer above the widget it opened: small blob, then what it said.
private struct LayaLine: View {
    let state: NotchState
    let task: AgentTask

    var body: some View {
        HStack(spacing: 8) {
            BlobView(size: 16, state: state.blob, paused: false)
            ThinkingText(base: state.headline(at: .now), animated: state.isWorking)
                .font(.system(size: 12.5, weight: .semibold))
                .tracking(-0.15)
                .foregroundStyle(Glass.text)
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10)
        .frame(height: 26)
        .glassCard(radius: 9)
    }
}

/// The tab bar in its own glass capsule, floating under the open notch.
struct FloatingTabBar: View {
    let state: NotchState
    let hub: HubModel

    var body: some View {
        HubTabBar(tabs: hub.settings.tabs, selected: state.tab) { tab in
            guard tab != state.tab else { return }
            state.tab = tab
            hub.activate(tab)
        }
        .padding(.horizontal, 6)
        .frame(height: Theme.capsuleHeight)
        .background {
            ZStack {
                GlassBackdrop()
                Capsule().fill(Color.black.opacity(0.32))
            }
            .clipShape(Capsule())
        }
        .overlay(Capsule().strokeBorder(LinearGradient(colors: [.white.opacity(0.22), .white.opacity(0.06)],
                                                       startPoint: .top, endPoint: .bottom), lineWidth: 1))
        .shadow(color: .black.opacity(0.3), radius: 12, y: 6)
        .environment(\.colorScheme, .dark)
    }
}

/// Every widget not in the bar, as app-style tiles (the Home · Shelf · Music · Grid layout).
struct GridWidget: View {
    let tabs: [WidgetID]
    let open: (WidgetID) -> Void

    var body: some View {
        ScrollView(.vertical, showsIndicators: false) {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 7), spacing: 12) {
                ForEach(tabs) { tab in
                    Button { open(tab) } label: {
                        VStack(spacing: 6) {
                            Image(systemName: tab.symbol)
                                .font(.system(size: 18, weight: .semibold))
                                .foregroundStyle(.white)
                                .frame(width: 46, height: 46)
                                .background(RoundedRectangle(cornerRadius: 13, style: .continuous)
                                    .fill(LinearGradient(colors: [tab.tint.opacity(0.95), tab.tint.blend(.black, 0.35)],
                                                         startPoint: .top, endPoint: .bottom)))
                                .overlay(RoundedRectangle(cornerRadius: 13, style: .continuous)
                                    .strokeBorder(.white.opacity(0.18), lineWidth: 1))
                            Text(tab.title)
                                .font(.system(size: 10.5, weight: .semibold))
                                .foregroundStyle(Glass.text)
                                .lineLimit(1)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(PressableStyle())
                }
            }
            .padding(.vertical, 4)
        }
    }
}

/// Shrinks a touch while pressed.
struct PressableStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.94 : 1)
            .animation(.spring(response: 0.2, dampingFraction: 0.7), value: configuration.isPressed)
    }
}

/// Icon tabs; the selected one sits on a small glass tile that slides between them.
struct HubTabBar: View {
    let tabs: [WidgetID]
    let selected: WidgetID
    let select: (WidgetID) -> Void
    @Namespace private var ns

    var body: some View {
        // narrower once there are many tabs, so every one fits
        let dense = tabs.count > 15
        // a widget opened from the grid lights the grid tab
        let lit = tabs.contains(selected) ? selected : tabs.contains(.grid) ? .grid : selected
        HStack(spacing: dense ? 2 : 4) {
            ForEach(tabs) { tab in
                TabButton(tab: tab, selected: tab == lit, ns: ns, width: dense ? 30 : 34) { select(tab) }
            }
        }
        .animation(.spring(response: 0.32, dampingFraction: 0.8), value: lit)
    }

    private struct TabButton: View {
        let tab: WidgetID
        let selected: Bool
        let ns: Namespace.ID
        var width: CGFloat = 34
        let action: () -> Void
        @State private var hovering = false

        var body: some View {
            Button(action: action) {
                Image(systemName: tab.symbol)
                    .font(.system(size: width < 34 ? 12.5 : 13.5, weight: .semibold))
                    .foregroundStyle(selected ? Glass.text : hovering ? Glass.text.opacity(0.8) : Color.white.opacity(0.42))
                    .frame(width: width, height: 28)
                    .background {
                        if selected {
                            let shape = RoundedRectangle(cornerRadius: 8, style: .continuous)
                            shape.fill(LinearGradient(colors: [.white.opacity(0.16), .white.opacity(0.07)],
                                                      startPoint: .top, endPoint: .bottom))
                                .overlay(shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.24), .white.opacity(0.04)],
                                                                           startPoint: .top, endPoint: .bottom), lineWidth: 1))
                                .matchedGeometryEffect(id: "tab", in: ns)
                        }
                    }
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(tab.title)
            .onHover { hovering = $0 }
            .animation(.easeOut(duration: 0.15), value: hovering)
        }
    }
}
