import SwiftUI

/// Settings › Appearance: what the notch is made of, where it lives, its tabs and accent, the mascot.
/// Every choice is a small live picture of the notch.
struct AppearancePage: View {
    @State private var look = Appearance.shared
    @AppStorage(AgentCursor.enabledKey) private var agentCursor = true

    var body: some View {
        GlassSection(title: "Autm's cursor",
                     footer: "When Autm clicks or types for you, its own pointer in the mascot's colors glides there first. Your mouse stays yours.") {
            GlassRow(title: "Show Autm's cursor", symbol: "cursorarrow.motionlines") {
                Toggle("", isOn: $agentCursor).toggleStyle(GlassToggleStyle())
            }
        }
        VStack(alignment: .leading, spacing: 10) {
            heading("Surface")
            HStack(spacing: 12) {
                ForEach(Appearance.Surface.allCases) { s in
                    Tile(title: s.title, selected: look.surface == s) { look.surface = s } preview: {
                        MiniNotch(surface: s, floating: look.mode == .floating, capsule: look.tabBar == .floating)
                    }
                }
            }
            if look.surface != .black {
                GlassSection(title: nil) {
                    GlassRow(title: "Glass", detail: look.glassAmount < 0.35 ? "Mostly black" : look.glassAmount > 0.75 ? "Mostly glass" : "Balanced",
                             symbol: "circle.lefthalf.filled") {
                        Slider(value: $look.glassAmount, in: 0...1).frame(width: 180)
                    }
                }
            }
        }
        VStack(alignment: .leading, spacing: 10) {
            heading("Where it lives")
            HStack(spacing: 12) {
                ForEach(Appearance.Mode.allCases) { m in
                    Tile(title: m.title, selected: look.mode == m) { look.mode = m } preview: {
                        MiniNotch(surface: look.surface, floating: m == .floating, capsule: look.tabBar == .floating)
                    }
                }
            }
        }
        VStack(alignment: .leading, spacing: 10) {
            heading("Tabs")
            HStack(spacing: 12) {
                ForEach(Appearance.TabBar.allCases) { t in
                    Tile(title: t.title, selected: look.tabBar == t) { look.tabBar = t } preview: {
                        MiniNotch(surface: look.surface, floating: look.mode == .floating, capsule: t == .floating, inlineBar: t == .inline)
                    }
                }
            }
            HStack(spacing: 12) {
                ForEach(Appearance.Layout.allCases) { l in
                    Tile(title: l.title, selected: look.layout == l, height: 64) { look.layout = l } preview: {
                        HStack(spacing: 5) {
                            ForEach((l == .classic ? Array(WidgetID.tabs.prefix(9)) : WidgetID.droppyTabs)) { tab in
                                Image(systemName: tab.symbol).font(.system(size: 10, weight: .semibold))
                                    .foregroundStyle(.white.opacity(tab == .home ? 1 : 0.55))
                            }
                        }
                    }
                }
            }
        }
        VStack(alignment: .leading, spacing: 10) {
            heading("Accent")
            HStack(spacing: 10) {
                ForEach(Appearance.Accent.allCases) { a in
                    Button { look.accent = a } label: {
                        Circle().fill(a.color)
                            .frame(width: 26, height: 26)
                            .overlay(Circle().strokeBorder(.white, lineWidth: look.accent == a ? 2.5 : 0).padding(-4))
                            .padding(4)
                    }
                    .buttonStyle(.plain)
                    .help(a.rawValue.capitalized)
                }
            }
            .padding(.leading, 4)
        }
        GlassSection(title: "The mascot", footer: "Autm's cloud lives in the notch, Home, onboarding, the menu bar and its cursor. Its eyes follow your pointer; its face shows what Autm is doing.") {
            MascotPreview()
        }
        GlassSection(title: "Closed notch") {
            GlassRow(title: "Banners", detail: "Charging, a drive, the VPN, Focus and AirDrop grow into two lines for a moment",
                     symbol: "rectangle.expand.vertical") {
                Toggle("", isOn: $look.banners).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Satellites", detail: "High Alert and a running timer as small circles beside the notch",
                     symbol: "circle.circle") {
                Toggle("", isOn: $look.satellites).toggleStyle(GlassToggleStyle())
            }
        }
    }

    private func heading(_ s: String) -> some View {
        Text(s).font(.system(size: 12, weight: .semibold)).foregroundStyle(Glass.muted).padding(.leading, 4)
    }
}

/// A choice shown as a picture, with its name under it; ringed in the accent when picked.
private struct Tile<Preview: View>: View {
    let title: String
    let selected: Bool
    var height: CGFloat = 92
    let action: () -> Void
    @ViewBuilder var preview: Preview

    var body: some View {
        Button(action: action) {
            VStack(spacing: 8) {
                ZStack {
                    LinearGradient(colors: [Color(red: 0.1, green: 0.14, blue: 0.55), Color(red: 0.18, green: 0.3, blue: 0.9)],
                                   startPoint: .top, endPoint: .bottom)
                    preview
                }
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(selected ? Glass.accent : .white.opacity(0.1), lineWidth: selected ? 2.5 : 1))
                Text(title)
                    .font(.system(size: 12, weight: selected ? .semibold : .medium))
                    .foregroundStyle(selected ? .white : Glass.muted)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .animation(.easeOut(duration: 0.15), value: selected)
    }
}

/// The open notch in miniature: its surface, notch or island, and its tab bar.
private struct MiniNotch: View {
    let surface: Appearance.Surface
    let floating: Bool
    let capsule: Bool
    var inlineBar = false

    var body: some View {
        let shape = NotchShape(topRadius: 6, bottomRadius: 12, floating: floating)
        VStack(spacing: 4) {
            ZStack(alignment: .bottom) {
                shape.fill(fill)
                if inlineBar { bar.padding(.bottom, 5) }
            }
            .frame(width: 128, height: 46)
            .overlay(shape.stroke(.white.opacity(surface == .black ? 0 : 0.18), lineWidth: 0.5))
            if capsule {
                bar.padding(.horizontal, 6).frame(height: 12)
                    .background(Capsule().fill(.white.opacity(0.18)))
            }
        }
        .padding(.top, floating ? 8 : 0)
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var fill: AnyShapeStyle {
        switch surface {
        case .black: AnyShapeStyle(Color.black)
        case .dynamicGlass: AnyShapeStyle(LinearGradient(stops: [.init(color: .black, location: 0), .init(color: .black, location: 0.4),
                                                                .init(color: .black.opacity(0.35), location: 1)],
                                                        startPoint: .top, endPoint: .bottom))
        case .glass: AnyShapeStyle(Color.black.opacity(0.35))
        }
    }

    private var bar: some View {
        HStack(spacing: 6) {
            ForEach(0..<4, id: \.self) { i in
                Circle().fill(.white.opacity(i == 0 ? 0.9 : 0.45)).frame(width: 4, height: 4)
            }
        }
    }
}

/// Settings › Shelf & Basket.
struct ShelfPage: View {
    @State private var look = Appearance.shared

    var body: some View {
        GlassSection(title: "Basket", footer: "Jiggle a file while you drag it and a small tray appears under the pointer. Drop it there, go find where it belongs, then drag it out.") {
            GlassRow(title: "Jiggle to open the Basket", symbol: "tray.and.arrow.down") {
                Toggle("", isOn: $look.basket).toggleStyle(GlassToggleStyle())
            }
        }
        GlassSection(title: "Shelf", footer: "Drop anything on the notch to keep it on the Shelf. Select files to zip them, convert images (JPEG, PNG, HEIC, TIFF, PDF) or videos (MP4), or AirDrop them. Results are saved next to the originals.") {
            GlassRow(title: "Drag onto the notch", detail: "Keep, AirDrop, Zip or Convert appear as you drag over the Shelf",
                     symbol: "square.grid.2x2")
        }
    }
}

/// Settings › Sound: per-app volume and where sound plays.
struct SoundPage: View {
    var body: some View {
        GlassSection(title: "Per-app volume", footer: "Open the Sound tab in the notch and drag an app's bar. Below 100%, Autm plays that app's sound through a private tap on this Mac (macOS asks once to allow audio capture). Nothing is recorded or sent. At 100% the app plays on its own again.") {
            GlassRow(title: "Sound tab", detail: "Spotify, Safari, Discord… each with its own level", symbol: "slider.horizontal.3")
        }
        GlassSection(title: "Play on", footer: "In Now Playing, the output button lists this Mac's outputs and, for Music, your AirPlay speakers with their own volume.") {
            GlassRow(title: "Outputs and AirPlay", detail: "Speakers, AirPods, displays, Apple TV, HomePod", symbol: "airplayaudio")
        }
    }
}

/// The cloud in each of its moods; click it and it cheers.
struct MascotPreview: View {
    @State private var cheer = 0                       // > 0 while the big one is happy
    private let moods: [BlobState] = [.listening, .thinking, .speaking, .done, .alert, .sleep]

    var body: some View {
        HStack(spacing: 20) {
            Button { celebrate() } label: {
                BlobView(size: 96, state: cheer > 0 ? .happy : .idle)
                    .frame(width: 112, height: 112)
                    .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(.black.opacity(0.4)))
                    .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(.white.opacity(0.08), lineWidth: 1))
            }
            .buttonStyle(.plain)
            .help("Say hi")
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(52), spacing: 10), count: 3), alignment: .leading, spacing: 10) {
                ForEach(moods) { s in
                    VStack(spacing: 3) {
                        BlobView(size: 40, state: s, level: s == .listening ? 0.5 : 0)
                        Text(s.rawValue.capitalized).font(.system(size: 10)).foregroundStyle(Glass.muted)
                    }
                }
            }
            Spacer(minLength: 0)
        }
        .padding(16)
    }

    private func celebrate() {
        cheer += 1
        Task {
            try? await Task.sleep(for: .seconds(1.6))
            cheer -= 1
        }
    }
}
