import AppKit
import Observation
import SwiftUI

/// How the notch looks (Settings › Appearance). Saved in UserDefaults; every notch view reads the
/// shared instance, so a change shows at once.
@Observable
final class Appearance {
    static let shared = Appearance()

    /// What the open notch is made of.
    enum Surface: String, CaseIterable, Identifiable {
        case black            // solid, like the hardware notch
        case dynamicGlass     // black at the notch, melting into frosted glass
        case glass            // frosted glass all the way up
        var id: String { rawValue }
        var title: String {
            switch self {
            case .black: "Black"
            case .dynamicGlass: "Dynamic Glass"
            case .glass: "Glass"
            }
        }
    }

    /// Where it lives.
    enum Mode: String, CaseIterable, Identifiable {
        case attached         // grows out of the notch (or the top edge)
        case floating         // an island just below the menu bar
        var id: String { rawValue }
        var title: String { self == .attached ? "Notch" : "Floating island" }
    }

    /// The hub's tab bar.
    enum TabBar: String, CaseIterable, Identifiable {
        case floating         // a glass capsule below the notch
        case inline           // a row inside it
        var id: String { rawValue }
        var title: String { self == .floating ? "Floating capsule" : "Inside the notch" }
    }

    /// Which tabs the hub has.
    enum Layout: String, CaseIterable, Identifiable {
        case classic          // every widget its own tab
        case droppy           // Home (your widgets), Shelf, Music, and a grid of the rest
        var id: String { rawValue }
        var title: String { self == .classic ? "All tabs" : "Home, Shelf, Music, Grid" }
    }

    enum Accent: String, CaseIterable, Identifiable {
        case emerald, blue, indigo, violet, pink, orange, amber, graphite
        var id: String { rawValue }
        var color: Color {
            switch self {
            case .emerald: Color(red: 0.063, green: 0.725, blue: 0.506)
            case .blue: Color(red: 0.2, green: 0.52, blue: 1.0)
            case .indigo: Color(red: 0.4, green: 0.42, blue: 1.0)
            case .violet: Color(red: 0.62, green: 0.4, blue: 1.0)
            case .pink: Color(red: 1.0, green: 0.36, blue: 0.6)
            case .orange: Color(red: 1.0, green: 0.52, blue: 0.2)
            case .amber: Color(red: 0.961, green: 0.62, blue: 0.043)
            case .graphite: Color(white: 0.78)
            }
        }
    }

    var surface: Surface { didSet { save(surface.rawValue, Keys.surface) } }
    var mode: Mode { didSet { save(mode.rawValue, Keys.mode) } }
    var tabBar: TabBar { didSet { save(tabBar.rawValue, Keys.tabBar) } }
    var layout: Layout { didSet { save(layout.rawValue, Keys.layout) } }
    var accent: Accent { didSet { save(accent.rawValue, Keys.accent) } }
    /// 0 mostly black ... 1 mostly glass (Dynamic Glass and Glass).
    var glassAmount: Double { didSet { save(glassAmount, Keys.glass) } }
    /// Small round activities beside the closed notch (keep-awake, a running timer).
    var satellites: Bool { didSet { save(satellites, Keys.satellites) } }
    /// The closed notch's activity grows into a two-line banner for a moment (charging, a drive, VPN).
    var banners: Bool { didSet { save(banners, Keys.banners) } }
    /// Jiggle a drag to get the Basket.
    var basket: Bool { didSet { save(basket, Keys.basket) } }

    private enum Keys {
        static let surface = "AUTMLookSurface", mode = "AUTMLookMode", tabBar = "AUTMLookTabBar"
        static let layout = "AUTMLookLayout", accent = "AUTMLookAccent", glass = "AUTMLookGlass"
        static let satellites = "AUTMLookSatellites", banners = "AUTMLookBanners", basket = "AUTMLookBasket"
    }

    init(defaults d: UserDefaults = .standard) {
        surface = d.string(forKey: Keys.surface).flatMap(Surface.init(rawValue:)) ?? .dynamicGlass
        mode = d.string(forKey: Keys.mode).flatMap(Mode.init(rawValue:)) ?? .attached
        tabBar = d.string(forKey: Keys.tabBar).flatMap(TabBar.init(rawValue:)) ?? .floating
        layout = d.string(forKey: Keys.layout).flatMap(Layout.init(rawValue:)) ?? .classic
        accent = d.string(forKey: Keys.accent).flatMap(Accent.init(rawValue:)) ?? .emerald
        glassAmount = d.object(forKey: Keys.glass) as? Double ?? 0.6
        satellites = d.object(forKey: Keys.satellites) as? Bool ?? true
        banners = d.object(forKey: Keys.banners) as? Bool ?? true
        basket = d.object(forKey: Keys.basket) as? Bool ?? true
    }

    private func save(_ value: Any, _ key: String) { UserDefaults.standard.set(value, forKey: key) }
}

// MARK: Glass backdrop

/// Frosted glass that blurs whatever is behind the window (the desktop, other apps).
struct GlassBackdrop: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .hudWindow

    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = material
        v.blendingMode = .behindWindow
        v.state = .active
        v.isEmphasized = true
        v.appearance = NSAppearance(named: .darkAqua)
        return v
    }

    func updateNSView(_ v: NSVisualEffectView, context: Context) {
        v.material = material
    }
}

/// The notch's fill: black, black melting into glass, or glass. `open` animates between the closed
/// notch (always black, so it disappears into the hardware notch) and the open surface.
struct NotchSurface<S: Shape>: View {
    let shape: S
    let open: Bool
    var look = Appearance.shared

    var body: some View {
        let glassy = open && look.surface != .black
        ZStack {
            shape.fill(Color.black)
            if glassy {
                GlassBackdrop()
                    .clipShape(shape)
                    .transition(.opacity)
                shape.fill(fade)
                    .transition(.opacity)
                // a lit hairline along the glass edge, brightest at the bottom
                shape.stroke(LinearGradient(colors: [.clear, .white.opacity(0.06), .white.opacity(0.22)],
                                            startPoint: .top, endPoint: .bottom), lineWidth: 1)
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.3), value: glassy)
    }

    /// Black over the glass: opaque at the notch, thinning toward the bottom (Dynamic Glass), or a
    /// light even veil (Glass). `glassAmount` decides how much glass shows through.
    private var fade: LinearGradient {
        let g = look.glassAmount
        switch look.surface {
        case .glass:
            let a = 0.62 - 0.4 * g
            return LinearGradient(colors: [.black.opacity(a + 0.12), .black.opacity(a)], startPoint: .top, endPoint: .bottom)
        default:
            let end = 0.72 - 0.55 * g
            return LinearGradient(stops: [.init(color: .black, location: 0),
                                          .init(color: .black, location: 0.34 - 0.12 * g),
                                          .init(color: .black.opacity(end + (1 - end) * 0.35), location: 0.62),
                                          .init(color: .black.opacity(end), location: 1)],
                                  startPoint: .top, endPoint: .bottom)
        }
    }
}

extension Color {
    /// This color moved `t` of the way toward `other` (works before macOS 15's `mix`).
    func blend(_ other: Color, _ t: Double) -> Color {
        let a = NSColor(self).usingColorSpace(.sRGB) ?? .white
        return Color(nsColor: a.blended(withFraction: t, of: NSColor(other).usingColorSpace(.sRGB) ?? .black) ?? a)
    }
}
