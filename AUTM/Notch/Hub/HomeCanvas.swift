import SwiftUI
import UniformTypeIdentifiers

/// A card you can put on Home. Each one is a small view of a store the hub already keeps.
enum HomeCard: String, CaseIterable, Identifiable, Codable {
    case agent, today, nowPlaying, focus, weather, system, clipboard, shelf, usage, highAlert, record

    var id: String { rawValue }

    var title: String {
        switch self {
        case .agent: "Autm"
        case .today: "Calendar"
        case .nowPlaying: "Now Playing"
        case .focus: "Focus"
        case .weather: "Weather"
        case .system: "System"
        case .clipboard: "Clipboard"
        case .shelf: "File Tray"
        case .usage: "AI Usage"
        case .highAlert: "High Alert"
        case .record: "Record"
        }
    }

    var symbol: String {
        switch self {
        case .agent: "sparkle"
        case .today: "calendar"
        case .nowPlaying: "music.note"
        case .focus: "timer"
        case .weather: "cloud.sun.fill"
        case .system: "gauge.with.dots.needle.33percent"
        case .clipboard: "doc.on.clipboard"
        case .shelf: "tray.full.fill"
        case .usage: "chart.pie.fill"
        case .highAlert: "cup.and.saucer.fill"
        case .record: "record.circle"
        }
    }

    var tint: Color {
        switch self {
        case .agent: Color(red: 0.45, green: 0.5, blue: 1.0)
        case .today: Color(red: 1.0, green: 0.3, blue: 0.3)
        case .nowPlaying: Color(red: 1.0, green: 0.28, blue: 0.42)
        case .focus: Color(red: 1.0, green: 0.6, blue: 0.15)
        case .weather: Color(red: 0.25, green: 0.6, blue: 1.0)
        case .system: Color(red: 0.4, green: 0.8, blue: 0.5)
        case .clipboard: Color(red: 0.3, green: 0.62, blue: 1.0)
        case .shelf: Color(red: 0.35, green: 0.55, blue: 1.0)
        case .usage: Color(red: 0.6, green: 0.45, blue: 1.0)
        case .highAlert: Color(red: 0.95, green: 0.6, blue: 0.2)
        case .record: Color(red: 1.0, green: 0.3, blue: 0.3)
        }
    }

    /// Cards that need the whole width to read well.
    var wide: Bool { self == .nowPlaying || self == .usage }

    static let `default`: [HomeCard] = [.agent, .today, .nowPlaying]
    static let maxOnHome = 3
}

/// Which cards are on Home, in order. Saved in UserDefaults.
@Observable
final class HomeLayout {
    var cards: [HomeCard] { didSet { UserDefaults.standard.set(cards.map(\.rawValue), forKey: Self.key) } }
    private static let key = "AUTMHomeCards"

    init() {
        let saved = (UserDefaults.standard.stringArray(forKey: Self.key) ?? []).compactMap(HomeCard.init(rawValue:))
        cards = saved.isEmpty ? HomeCard.default : saved
    }
}

/// Home: your cards side by side. The pencil in the header turns on editing: each card gets a dashed
/// outline and a − to take it off, a row of every card sits below to add one, cards drag to reorder,
/// and ✕ / ✓ cancel or keep the change.
struct HomeCanvas: View {
    let state: NotchState
    let hub: HubModel
    @State private var draft: [HomeCard] = []
    /// The card being dragged, and how far the pointer has moved since it was picked up.
    @State private var lifted: HomeCard?
    @State private var drag: CGFloat = 0
    /// Where the lifted card started (its left edge), so it stays under the pointer as others move.
    @State private var liftX: CGFloat = 0

    private var layout: HomeLayout { hub.home }
    private var editing: Bool { state.editingHome }
    private static let gap: CGFloat = 12

    var body: some View {
        let cards = editing ? draft : layout.cards
        VStack(spacing: 10) {
            if cards.isEmpty {
                HomeWidget(state: state, hub: hub)
            } else {
                GeometryReader { g in
                    let frames = Self.frames(cards, width: g.size.width)
                    ZStack(alignment: .topLeading) {
                        ForEach(Array(cards.enumerated()), id: \.element) { i, card in
                            let f = frames[i]
                            let x = lifted == card ? liftX + drag : f.minX
                            tile(card, index: i, frames: frames, cards: cards)
                                .frame(width: f.width, height: g.size.height)
                                .offset(x: x)
                                .zIndex(lifted == card ? 10 : 0)
                        }
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .padding(.top, editing ? 6 : 0)
            }
            if editing {
                palette
                    .transition(.opacity.combined(with: .move(edge: .bottom)))
            }
        }
        .animation(.spring(response: 0.38, dampingFraction: 0.8), value: editing)
        .animation(.spring(response: 0.34, dampingFraction: 0.78), value: draft)
        .onChange(of: editing, initial: true) { _, on in
            if on { draft = layout.cards }
            lifted = nil
        }
    }

    /// Each card's slot: widths by weight (Now Playing and AI Usage get a bigger share).
    private static func frames(_ cards: [HomeCard], width: CGFloat) -> [CGRect] {
        let weights = cards.map { $0.wide ? 1.45 : 1.0 }
        let unit = (width - gap * CGFloat(max(0, cards.count - 1))) / CGFloat(weights.reduce(0, +))
        var x: CGFloat = 0
        return weights.map { w in
            defer { x += unit * w + gap }
            return CGRect(x: x, y: 0, width: unit * w, height: 0)
        }
    }

    @ViewBuilder private func tile(_ card: HomeCard, index: Int, frames: [CGRect], cards: [HomeCard]) -> some View {
        let up = lifted == card
        let shape = RoundedRectangle(cornerRadius: 20, style: .continuous)
        HomeCardView(card: card, state: state, hub: hub)
            .padding(14)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .allowsHitTesting(!editing)
            .background(shape.fill(LinearGradient(colors: [.white.opacity(0.075), .white.opacity(0.03)],
                                                  startPoint: .top, endPoint: .bottom)))
            .overlay(shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.14), .white.opacity(0.04)],
                                                       startPoint: .top, endPoint: .bottom), lineWidth: 1))
            .clipShape(shape)                                     // nothing spills into the next card
            .overlay {
                if editing {
                    shape.strokeBorder(.white.opacity(up ? 0.75 : 0.4), style: StrokeStyle(lineWidth: 1.5, dash: [6, 5]))
                }
            }
            .overlay(alignment: .topLeading) {
                if editing {
                    Button { remove(card) } label: {
                        Image(systemName: "minus")
                            .font(.system(size: 10, weight: .heavy))
                            .foregroundStyle(.white)
                            .frame(width: 22, height: 22)
                            .background(Circle().fill(Color(red: 0.86, green: 0.22, blue: 0.24)))
                            .overlay(Circle().strokeBorder(.black.opacity(0.4), lineWidth: 1))
                            .shadow(color: .black.opacity(0.4), radius: 3, y: 1)
                    }
                    .buttonStyle(PressableStyle())
                    .offset(x: -7, y: -7)
                    .help("Take \(card.title) off Home")
                    .transition(.scale(scale: 0.3).combined(with: .opacity))
                }
            }
            .scaleEffect(up ? 1.05 : editing ? 0.94 : 1)
            .shadow(color: .black.opacity(up ? 0.5 : 0), radius: up ? 18 : 0, y: up ? 10 : 0)
            .modifier(Jiggle(on: editing && !up, seed: index))
            .contentShape(Rectangle())
            .gesture(editing ? reorder(card, frames: frames, cards: cards) : nil)
            .animation(.spring(response: 0.3, dampingFraction: 0.7), value: up)
            .transition(.scale(scale: 0.7).combined(with: .opacity))
            .help(editing ? "Drag to move" : "")
    }

    /// Pick a card up and slide it: when its middle passes a neighbour's middle they swap places.
    private func reorder(_ card: HomeCard, frames: [CGRect], cards: [HomeCard]) -> some Gesture {
        DragGesture(minimumDistance: 3, coordinateSpace: .local)
            .onChanged { v in
                if lifted != card {
                    lifted = card
                    liftX = frames[cards.firstIndex(of: card) ?? 0].minX
                    NSHapticFeedbackManager.defaultPerformer.perform(.generic, performanceTime: .now)
                }
                drag = v.translation.width
                guard let from = draft.firstIndex(of: card) else { return }
                let mid = liftX + drag + frames[from].width / 2
                let target = frames.indices.min { abs(frames[$0].midX - mid) < abs(frames[$1].midX - mid) } ?? from
                if target != from {
                    draft.move(fromOffsets: IndexSet(integer: from), toOffset: target > from ? target + 1 : target)
                    NSHapticFeedbackManager.defaultPerformer.perform(.alignment, performanceTime: .now)
                }
            }
            .onEnded { _ in
                withAnimation(.spring(response: 0.34, dampingFraction: 0.75)) {
                    lifted = nil
                    drag = 0
                }
            }
    }

    private func remove(_ card: HomeCard) {
        draft.removeAll { $0 == card }
    }

    /// Every card as a tile (a check on the ones on Home), then cancel and keep.
    private var palette: some View {
        HStack(spacing: 10) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    ForEach(HomeCard.allCases) { card in
                        let on = draft.contains(card)
                        Button { toggle(card) } label: {
                            VStack(spacing: 4) {
                                Image(systemName: card.symbol)
                                    .font(.system(size: 15, weight: .semibold))
                                    .foregroundStyle(.white)
                                    .frame(width: 38, height: 38)
                                    .background(RoundedRectangle(cornerRadius: 11, style: .continuous)
                                        .fill(LinearGradient(colors: [card.tint, card.tint.blend(.black, 0.35)],
                                                             startPoint: .top, endPoint: .bottom)))
                                    .overlay(alignment: .bottomTrailing) {
                                        if on {
                                            Image(systemName: "checkmark.circle.fill")
                                                .font(.system(size: 13, weight: .bold))
                                                .foregroundStyle(.white, Color(red: 0.2, green: 0.5, blue: 1.0))
                                                .offset(x: 4, y: 4)
                                        }
                                    }
                                    .opacity(on ? 0.6 : 1)
                                Text(card.title)
                                    .font(.system(size: 9.5, weight: .semibold))
                                    .foregroundStyle(on ? Glass.muted : Glass.text)
                                    .lineLimit(1)
                                    .frame(width: 54)
                            }
                        }
                        .buttonStyle(PressableStyle())
                        .help(on ? "Remove \(card.title)" : "Add \(card.title)")
                    }
                }
                .padding(.horizontal, 2)
            }
            Spacer(minLength: 4)
            Button { state.editingHome = false } label: {
                Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
                    .frame(width: 34, height: 34).background(Circle().fill(.white.opacity(0.12)))
            }
            .buttonStyle(PressableStyle()).help("Cancel")
            Button {
                layout.cards = draft
                state.editingHome = false
            } label: {
                Image(systemName: "checkmark").font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
                    .frame(width: 34, height: 34).background(Circle().fill(Color(red: 0.2, green: 0.5, blue: 1.0)))
            }
            .buttonStyle(PressableStyle()).help("Keep")
        }
        .frame(height: 60)
    }

    private func toggle(_ card: HomeCard) {
        if let i = draft.firstIndex(of: card) {
            draft.remove(at: i)
        } else {
            if draft.count >= HomeCard.maxOnHome { draft.removeFirst() }
            draft.append(card)
        }
    }

}

/// Edit mode's wobble, a little different per card, like icons on a Home Screen being arranged.
private struct Jiggle: ViewModifier {
    let on: Bool
    let seed: Int

    func body(content: Content) -> some View {
        if on {
            TimelineView(.animation(minimumInterval: 1 / 30)) { ctx in
                let t = ctx.date.timeIntervalSinceReferenceDate
                content.rotationEffect(.degrees(0.9 * sin(t * 11 + Double(seed) * 1.7)))
            }
        } else {
            content
        }
    }
}

// MARK: The cards

struct HomeCardView: View {
    let card: HomeCard
    let state: NotchState
    let hub: HubModel

    var body: some View {
        switch card {
        case .agent: AgentCard(state: state)
        case .today: DayStrip(state: state, hub: hub)
        case .nowPlaying: MusicRow(state: state, hub: hub)
        case .focus: FocusCard(timers: hub.timers)
        case .weather: WeatherCard(store: hub.weather, settings: hub.settings)
        case .system: SystemCard(store: hub.system)
        case .clipboard: ClipboardCard(store: hub.clipboard)
        case .shelf: ShelfCard(store: hub.shelf) { state.tab = .shelf; hub.activate(.shelf) }
        case .usage: UsageRingsCard(store: hub.usage)
        case .highAlert: HighAlertCard()
        case .record: RecordCard(recorder: ScreenRecorder.shared)
        }
    }
}

/// The orb, a hello and what it's up to.
private struct AgentCard: View {
    let state: NotchState

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            BlobView(size: 58, state: state.blob, level: state.micLevel)
                .frame(width: 62, height: 62, alignment: .leading)
            Text("Hi, \(HomeWidget.firstName)")
                .font(.system(size: 22, weight: .bold))
                .tracking(-0.6)
                .foregroundStyle(.white)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            TimelineView(.periodic(from: .now, by: 6)) { ctx in
                let line = state.headline(at: ctx.date)
                Text(line)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(Glass.muted)
                    .lineLimit(2)
                    .id(line)
                    .transition(.opacity)
                    .animation(Theme.textSwap, value: line)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A running timer with pause and stop; else Focus / Break and three quick starts.
private struct FocusCard: View {
    let timers: TimerStore
    @State private var breakMode = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            VStack(alignment: .leading, spacing: 10) {
                if let t = timers.timers.first {
                    HStack(spacing: 10) {
                        CircleButton(symbol: t.isPaused ? "play.fill" : "pause.fill", tint: Glass.amber) { timers.togglePause(t.id) }
                        CircleButton(symbol: "xmark", tint: .white) { timers.cancel(t.id) }
                    }
                    Spacer(minLength: 0)
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(t.label).font(.system(size: 12, weight: .semibold)).foregroundStyle(Glass.amber.opacity(0.85))
                            .lineLimit(1)
                        Text(TimerStore.format(t.remaining(at: ctx.date)))
                            .font(.system(size: 34, weight: .bold).monospacedDigit())
                            .foregroundStyle(Glass.amber)
                            .contentTransition(.numericText(countsDown: true))
                    }
                } else {
                    HStack(spacing: 6) {
                        Chip(title: "Focus", on: !breakMode) { breakMode = false }
                        Chip(title: "Break", on: breakMode) { breakMode = true }
                    }
                    Spacer(minLength: 0)
                    HStack(spacing: 8) {
                        ForEach(breakMode ? [5, 10, 15] : [15, 25, 45], id: \.self) { m in
                            Button { timers.start(seconds: Double(m) * 60, label: breakMode ? "Break" : "Focus") } label: {
                                Text("\(m)m")
                                    .font(.system(size: 14, weight: .bold).monospacedDigit())
                                    .foregroundStyle(Glass.amber)
                                    .frame(width: 50, height: 34)
                                    .background(Capsule().fill(Glass.amber.opacity(0.16)))
                            }
                            .buttonStyle(PressableStyle())
                        }
                    }
                }
            }
            .animation(.smooth, value: timers.timers.first?.remaining(at: ctx.date))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct Chip: View {
    let title: String
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 12.5, weight: .bold))
                .foregroundStyle(on ? Glass.amber : .white.opacity(0.6))
                .padding(.horizontal, 12).frame(height: 26)
                .background(Capsule().fill(on ? Glass.amber.opacity(0.22) : .white.opacity(0.08)))
        }
        .buttonStyle(PressableStyle())
    }
}

/// A round control in the card style (pause, stop).
struct CircleButton: View {
    let symbol: String
    var tint: Color = .white
    var size: CGFloat = 36
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: size * 0.38, weight: .bold))
                .foregroundStyle(tint)
                .frame(width: size, height: size)
                .background(Circle().fill(tint.opacity(tint == .white ? 0.12 : 0.22)))
        }
        .buttonStyle(PressableStyle())
    }
}

private struct WeatherCard: View {
    let store: WeatherStore
    let settings: HubSettings

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let now = store.now {
                HStack(spacing: 8) {
                    Image(systemName: WeatherStore.symbol(now.code, day: now.isDay))
                        .symbolRenderingMode(.multicolor)
                        .font(.system(size: 26))
                    Text(now.city).font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.muted).lineLimit(1)
                }
                Spacer(minLength: 0)
                Text("\(Int(now.temperature.rounded()))°")
                    .font(.system(size: 44, weight: .bold).monospacedDigit())
                    .tracking(-1.5)
                    .foregroundStyle(.white)
                if let d = now.days.first {
                    Text("\(WeatherStore.describe(now.code)) · H \(Int(d.high.rounded()))° L \(Int(d.low.rounded()))°")
                        .font(.system(size: 11.5, weight: .medium)).foregroundStyle(Glass.muted).lineLimit(1)
                }
            } else {
                Image(systemName: "cloud.sun").font(.system(size: 26)).foregroundStyle(Glass.faint)
                Text("Weather").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .task { await store.refreshIfNeeded() }
    }
}

private struct SystemCard: View {
    let store: SystemStore

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            bar("CPU", store.cpu, "cpu")
            bar("Memory", Double(store.memoryUsed) / Double(max(1, store.memoryTotal)), "memorychip")
            if let b = store.battery {
                bar(b.charging ? "Charging" : "Battery", Double(b.percent) / 100, b.charging ? "bolt.fill" : "battery.75percent")
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .onAppear { store.sample() }
    }

    private func bar(_ title: String, _ value: Double, _ symbol: String) -> some View {
        let v = min(1, max(0, value))
        return ZStack(alignment: .leading) {
            Capsule().fill(.white.opacity(0.08))
            GeometryReader { g in
                Capsule().fill(.white.opacity(0.28)).frame(width: max(30, g.size.width * v))
            }
            HStack(spacing: 6) {
                Image(systemName: symbol).font(.system(size: 10.5, weight: .semibold))
                Text(title).font(.system(size: 12, weight: .semibold))
                Spacer()
                Text("\(Int(v * 100))%").font(.system(size: 12, weight: .bold).monospacedDigit())
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 10)
        }
        .frame(height: 28)
    }
}

private struct ClipboardCard: View {
    let store: ClipboardStore

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("Clipboard", systemImage: "doc.on.clipboard")
                .font(.system(size: 11.5, weight: .semibold)).foregroundStyle(Glass.muted)
            if store.items.isEmpty {
                Text("Copy something and it shows up here").font(.system(size: 12.5)).foregroundStyle(Glass.faint)
            }
            ForEach(store.items.prefix(3)) { item in
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(item.text, forType: .string)
                } label: {
                    Text(item.text.replacingOccurrences(of: "\n", with: " "))
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 10).frame(height: 28)
                        .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(.white.opacity(0.07)))
                }
                .buttonStyle(PressableStyle())
                .help("Copy again")
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

private struct ShelfCard: View {
    let store: ShelfStore
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: -10) {
                    ForEach(store.items.prefix(4)) { item in
                        Group {
                            if let url = item.url, item.kind == .file {
                                Image(nsImage: NSWorkspace.shared.icon(forFile: url.path)).resizable()
                            } else {
                                Image(systemName: item.kind == .link ? "link" : "text.alignleft")
                                    .font(.system(size: 16)).foregroundStyle(.white)
                                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                                    .background(RoundedRectangle(cornerRadius: 8).fill(.white.opacity(0.1)))
                            }
                        }
                        .frame(width: 40, height: 40)
                    }
                    if store.items.isEmpty {
                        Image(systemName: "tray.and.arrow.down")
                            .font(.system(size: 26, weight: .medium)).foregroundStyle(Glass.faint)
                    }
                }
                Spacer(minLength: 0)
                Text(store.items.isEmpty ? "Drop files on the notch" : "\(store.items.count) on your shelf")
                    .font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// Each coding agent's plan as a ring: how much is left. The rings shrink to fit the card, and
/// below a size only the ring and its number show.
struct UsageRingsCard: View {
    let store: UsageStore

    var body: some View {
        GeometryReader { g in
            // tools with a plan limit first, then the busiest
            let all = store.providers.sorted { a, b in
                (a.limits.isEmpty ? 1 : 0, -a.todayTokens) < (b.limits.isEmpty ? 1 : 0, -b.todayTokens)
            }
            let fit = max(1, min(all.count, Int((g.size.width + 10) / 64)))
            let shown = Array(all.prefix(fit))
            let gap: CGFloat = 10
            let ring = min(54, max(34, (g.size.width - gap * CGFloat(shown.count - 1)) / CGFloat(max(1, shown.count)) - 8))
            HStack(spacing: gap) {
                ForEach(shown) { p in
                    let used = p.limits.map(\.used).max()
                    VStack(spacing: 5) {
                        ZStack {
                            Circle().stroke(.white.opacity(0.1), lineWidth: 4.5)
                            Circle().trim(from: 0, to: 1 - (used ?? 0))
                                .stroke(Self.color(p.id), style: StrokeStyle(lineWidth: 4.5, lineCap: .round))
                                .rotationEffect(.degrees(-90))
                            BrandMark(id: p.id).frame(width: ring * 0.4, height: ring * 0.4)
                        }
                        .frame(width: ring, height: ring)
                        Text(p.name).font(.system(size: 11, weight: .bold)).foregroundStyle(.white).lineLimit(1)
                            .minimumScaleFactor(0.8)
                        Text(used.map { "\(Int(((1 - $0) * 100).rounded()))% left" } ?? "\(Self.short(p.todayTokens)) today")
                            .font(.system(size: 10, weight: .medium).monospacedDigit()).foregroundStyle(Glass.muted)
                            .lineLimit(1).minimumScaleFactor(0.8)
                    }
                    .frame(maxWidth: .infinity)
                }
            }
            .frame(width: g.size.width, height: g.size.height)
        }
        .task { await store.refreshIfNeeded() }
    }

    static func color(_ id: String) -> Color {
        switch id {
        case "claude": Color(red: 0.95, green: 0.55, blue: 0.3)
        case "codex": Color(red: 0.35, green: 0.6, blue: 1.0)
        case "cursor": Color(white: 0.75)
        case "antigravity": Color(red: 0.45, green: 0.6, blue: 1.0)
        default: Color(red: 0.6, green: 0.45, blue: 1.0)
        }
    }

    static func short(_ n: Int) -> String {
        n >= 1_000_000 ? String(format: "%.1fM", Double(n) / 1e6) : n >= 1000 ? "\(n / 1000)K" : "\(n)"
    }
}

/// Keep the Mac awake: a big cup, on/off, and how long.
private struct HighAlertCard: View {
    @State private var awake = KeepAwake.shared

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { ctx in
            VStack(alignment: .leading, spacing: 8) {
                Button { awake.toggle() } label: {
                    Image(systemName: awake.isOn ? "cup.and.saucer.fill" : "cup.and.saucer")
                        .font(.system(size: 20, weight: .semibold))
                        .foregroundStyle(awake.isOn ? Glass.amber : .white.opacity(0.7))
                        .frame(width: 46, height: 46)
                        .background(Circle().fill(awake.isOn ? Glass.amber.opacity(0.2) : .white.opacity(0.08)))
                        .overlay(Circle().strokeBorder(awake.isOn ? Glass.amber.opacity(0.7) : .clear, lineWidth: 2))
                }
                .buttonStyle(PressableStyle())
                Spacer(minLength: 0)
                Text(awake.isOn ? "Staying awake" : "High Alert")
                    .font(.system(size: 13.5, weight: .bold)).foregroundStyle(.white)
                HStack(spacing: 6) {
                    ForEach(KeepAwake.presets, id: \.0) { name, seconds in
                        Button { awake.start(for: seconds) } label: {
                            Text(name).font(.system(size: 11, weight: .bold))
                                .foregroundStyle(.white.opacity(0.85))
                                .padding(.horizontal, 8).frame(height: 22)
                                .background(Capsule().fill(.white.opacity(0.09)))
                        }
                        .buttonStyle(PressableStyle())
                    }
                }
                if let left = awake.remainingText(at: ctx.date), awake.until != .distantFuture {
                    Text("\(left) left").font(.system(size: 10.5, weight: .medium)).foregroundStyle(Glass.muted)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }
}

/// Record the screen: one big button; while recording, the time and Stop.
private struct RecordCard: View {
    let recorder: ScreenRecorder

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            VStack(alignment: .leading, spacing: 8) {
                Button { recorder.isActive ? recorder.stop() : recorder.start() } label: {
                    ZStack {
                        Circle().strokeBorder(.white, lineWidth: 3).frame(width: 46, height: 46)
                        RoundedRectangle(cornerRadius: recorder.isActive ? 5 : 16, style: .continuous)
                            .fill(Glass.rose)
                            .frame(width: recorder.isActive ? 18 : 32, height: recorder.isActive ? 18 : 32)
                    }
                    .animation(.spring(response: 0.3, dampingFraction: 0.7), value: recorder.isActive)
                }
                .buttonStyle(PressableStyle())
                Spacer(minLength: 0)
                Text(recorder.isActive ? CallWing.elapsed(recorder.elapsed(at: ctx.date)) : "Screen Recording")
                    .font(.system(size: recorder.isActive ? 22 : 13.5, weight: .bold).monospacedDigit())
                    .foregroundStyle(recorder.isActive ? Glass.rose : .white)
                Text(recorder.lastError ?? (recorder.isActive ? "Saving to Movies when you stop" : "The whole screen, without the notch"))
                    .font(.system(size: 11, weight: .medium)).foregroundStyle(recorder.lastError == nil ? Glass.muted : Glass.rose)
                    .lineLimit(2)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }
}
