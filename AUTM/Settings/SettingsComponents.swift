import AppKit
import SwiftUI

/// Building blocks for the Settings window. Tokens and `glassCard` live in Theme/Glass.swift.

// MARK: window background

/// Behind-window blur (the "glass"), dark regardless of the system appearance.
struct VisualEffect: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .hudWindow

    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = material
        v.blendingMode = .behindWindow
        v.state = .active
        v.appearance = NSAppearance(named: .darkAqua)
        return v
    }

    func updateNSView(_ v: NSVisualEffectView, context: Context) {
        v.material = material
    }
}

// MARK: cards and rows

/// A grouped section: small title, then a glass card of rows separated by hairlines.
struct GlassSection<Content: View>: View {
    var title: String?
    var footer: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let title {
                Text(title)
                    .font(.system(size: 12, weight: .semibold))
                    .tracking(-0.1)
                    .foregroundStyle(Glass.muted)
                    .padding(.leading, 4)
            }
            VStack(spacing: 0) { content }      // separate rows with RowDivider()
                .glassCard()
            if let footer {
                Text(footer)
                    .font(.system(size: 11.5))
                    .tracking(-0.05)
                    .foregroundStyle(Glass.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 4)
            }
        }
    }
}

/// One line in a card: label (+ optional detail) on the left, a control on the right.
struct GlassRow<Trailing: View>: View {
    let title: String
    var detail: String?
    var symbol: String?
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(spacing: 12) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Glass.muted)
                    .frame(width: 18)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 13.5, weight: .medium))
                    .tracking(-0.2)
                    .foregroundStyle(Glass.text)
                    .lineLimit(2)
                    .help(title)
                if let detail {
                    Text(detail)
                        .font(.system(size: 11.5))
                        .tracking(-0.05)
                        .foregroundStyle(Glass.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 12)
            trailing
        }
        .padding(.horizontal, 16)
        .padding(.vertical, detail == nil ? 12 : 10)
        .frame(minHeight: 46)
    }
}

/// Before the backend has answered: a row that says so (instead of zeros and "nothing yet" that aren't true).
struct WaitingRow: View {
    var title = "Waiting for Autm…"
    var body: some View {
        GlassRow(title: title, detail: "This fills in once Autm's models are running", symbol: "hourglass") {
            ProgressView().controlSize(.small)
        }
        .transition(.opacity)
    }
}

extension GlassRow where Trailing == EmptyView {
    init(title: String, detail: String? = nil, symbol: String? = nil) {
        self.init(title: title, detail: detail, symbol: symbol) { EmptyView() }
    }
}

/// Hairline between rows in a card (macOS 14 has no Group(subviews:), so rows add it).
struct RowDivider: View {
    var body: some View {
        Rectangle().fill(Glass.hairline).frame(height: 1).padding(.leading, 16)
    }
}

/// Muted value text for the right side of a row.
struct RowValue: View {
    let text: String
    var body: some View {
        Text(text)
            .font(.system(size: 12.5, weight: .medium).monospacedDigit())
            .tracking(-0.1)
            .foregroundStyle(Glass.muted)
    }
}

// MARK: controls

/// spell.sh-style switch: recessed track, emerald gradient when on, lit knob that springs across.
struct GlassToggleStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        let on = configuration.isOn
        return HStack {
            configuration.label
            ZStack(alignment: on ? .trailing : .leading) {
                Capsule()
                    .fill(on ? AnyShapeStyle(LinearGradient(colors: [Glass.accent, Glass.accentDeep],
                                                            startPoint: .top, endPoint: .bottom))
                             : AnyShapeStyle(LinearGradient(colors: [.white.opacity(0.08), .white.opacity(0.14)],
                                                            startPoint: .top, endPoint: .bottom)))
                    .overlay(Capsule().strokeBorder(on ? .white.opacity(0.22) : .black.opacity(0.35), lineWidth: 1))
                    .shadow(color: on ? Glass.accent.opacity(0.45) : .clear, radius: 6)
                Circle()
                    .fill(LinearGradient(colors: [.white, Color(white: 0.86)], startPoint: .top, endPoint: .bottom))
                    .shadow(color: .black.opacity(0.35), radius: 1.5, y: 1)
                    .padding(2.5)
            }
            .frame(width: 38, height: 22)
            .contentShape(Capsule())
            .onTapGesture { configuration.isOn.toggle() }
            .animation(.spring(response: 0.28, dampingFraction: 0.72), value: on)
            .accessibilityElement()
            .accessibilityAddTraits(.isToggle)
            .accessibilityValue(on ? "on" : "off")
            .accessibilityAction { configuration.isOn.toggle() }
        }
    }
}

/// A key cap: raised gradient, darker bottom lip, engraved glyph.
struct KeyCap: View {
    let key: String
    var body: some View {
        Text(key)
            .font(.system(size: 12, weight: .semibold, design: .rounded))
            .foregroundStyle(Glass.text)
            .shadow(color: .black.opacity(0.6), radius: 0, y: 1)
            .padding(.horizontal, 8)
            .frame(minWidth: 26, minHeight: 24)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(LinearGradient(colors: [.white.opacity(0.16), .white.opacity(0.07)],
                                         startPoint: .top, endPoint: .bottom))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .strokeBorder(LinearGradient(colors: [.white.opacity(0.22), .black.opacity(0.4)],
                                                 startPoint: .top, endPoint: .bottom), lineWidth: 1)
            )
            .shadow(color: .black.opacity(0.4), radius: 0, y: 1.5)
    }
}

/// Small pill: "In memory", "v3", "Not downloaded"...
struct StatusChip: View {
    let text: String
    var color: Color = Glass.muted
    var dot = false

    var body: some View {
        HStack(spacing: 5) {
            if dot {
                Circle().fill(color).frame(width: 6, height: 6)
                    .shadow(color: color.opacity(0.8), radius: 3)
            }
            Text(text)
                .font(.system(size: 11, weight: .semibold))
                .tracking(-0.05)
                .foregroundStyle(dot ? Glass.text.opacity(0.85) : color)
        }
        .padding(.horizontal, 8)
        .frame(height: 22)
        .background(Capsule().fill(.white.opacity(0.06)))
        .overlay(Capsule().strokeBorder(.white.opacity(0.08), lineWidth: 1))
    }
}

// MARK: sidebar

/// Colored glass square holding a white symbol, like System Settings but softer.
struct SymbolTile: View {
    let symbol: String
    let color: Color
    var size: CGFloat = 24

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: size * 0.3, style: .continuous)
        Image(systemName: symbol)
            .font(.system(size: size * 0.5, weight: .semibold))
            .foregroundStyle(.white)
            .shadow(color: .black.opacity(0.25), radius: 0, y: 0.5)
            .frame(width: size, height: size)
            .background(shape.fill(LinearGradient(colors: [color, color.opacity(0.72)],
                                                  startPoint: .top, endPoint: .bottom)))
            .overlay(shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.35), .clear],
                                                       startPoint: .top, endPoint: .center), lineWidth: 1))
    }
}

struct SidebarItem: View {
    let title: String
    let symbol: String
    let color: Color
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 9, style: .continuous)
        Button(action: action) {
            HStack(spacing: 10) {
                SymbolTile(symbol: symbol, color: color, size: 22)
                Text(title)
                    .font(.system(size: 13.5, weight: selected ? .semibold : .medium))
                    .tracking(-0.2)
                    .foregroundStyle(selected ? .white : Glass.text.opacity(0.8))
                Spacer()
            }
            .padding(.horizontal, 8)
            .frame(height: 30)
            .background {
                if selected {
                    shape.fill(LinearGradient(colors: [.white.opacity(0.14), .white.opacity(0.07)],
                                              startPoint: .top, endPoint: .bottom))
                        .overlay(shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.2), .white.opacity(0.03)],
                                                                   startPoint: .top, endPoint: .bottom), lineWidth: 1))
                        .shadow(color: .black.opacity(0.25), radius: 4, y: 2)
                } else if hovering {
                    shape.fill(.white.opacity(0.05))
                }
            }
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.15), value: hovering)
        .animation(.easeOut(duration: 0.18), value: selected)
    }
}

// MARK: option cards

/// A row of big selectable cards (a picker with pictures): symbol or glyph on top, title below; the
/// chosen one gets an emerald edge and a soft glow.
struct OptionCards<Value: Hashable>: View {
    struct Option: Identifiable {
        var id: Value { value }
        let value: Value
        let title: String
        let symbol: String
        var glyph: String? = nil          // big text instead of the symbol ("°C")
    }

    @Binding var selection: Value
    let options: [Option]

    var body: some View {
        HStack(spacing: 10) {
            ForEach(options) { o in
                let on = o.value == selection
                let shape = RoundedRectangle(cornerRadius: 14, style: .continuous)
                Button { selection = o.value } label: {
                    VStack(spacing: 8) {
                        if let glyph = o.glyph {
                            Text(glyph).font(.system(size: 24, weight: .semibold, design: .rounded))
                        } else {
                            Image(systemName: o.symbol).font(.system(size: 20, weight: .medium))
                        }
                        Text(o.title).font(.system(size: 12.5, weight: .semibold)).tracking(-0.1)
                    }
                    .foregroundStyle(on ? Glass.text : Glass.muted)
                    .frame(maxWidth: .infinity, minHeight: 78)
                    .background(shape.fill(on ? Glass.accent.opacity(0.14) : .white.opacity(0.04)))
                    .overlay(shape.strokeBorder(on ? Glass.accent : .white.opacity(0.08), lineWidth: on ? 1.5 : 1))
                    .shadow(color: on ? Glass.accent.opacity(0.25) : .clear, radius: 8)
                    .contentShape(shape)
                }
                .buttonStyle(.plain)
                .animation(.easeOut(duration: 0.18), value: on)
            }
        }
    }
}
