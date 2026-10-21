import SwiftUI

/// SwiftUI take on spell.sh's Rich Button (dark mode): vertical gradient a touch translucent
/// at the bottom, 1px inner top highlight, soft drop shadow, engraved 1px text shadow,
/// brightness up on hover and down on press.
struct RichButtonStyle: ButtonStyle {
    enum Tint {
        case light      // spell "default" in dark mode: zinc-100 with dark text
        case zinc       // quiet secondary
        case emerald    // success / go
        case rose       // destructive

        var top: Color {
            switch self {
            case .light: Color(red: 0.957, green: 0.957, blue: 0.961)    // zinc-100
            case .zinc: Color(red: 0.247, green: 0.247, blue: 0.275)     // zinc-700
            case .emerald: Color(red: 0.020, green: 0.588, blue: 0.412)  // emerald-600
            case .rose: Color(red: 0.882, green: 0.114, blue: 0.282)     // rose-600
            }
        }
        /// Bottom of the gradient: same color, slightly see-through.
        var bottom: Color { top.opacity(self == .light ? 0.85 : 0.75) }
        var text: Color { self == .light ? Color(red: 0.094, green: 0.094, blue: 0.106) : .white }  // zinc-900
        var textShadow: Color {
            switch self {
            case .light: .white
            case .zinc: Color(red: 0.153, green: 0.153, blue: 0.165)     // zinc-800
            case .emerald: Color(red: 0.024, green: 0.373, blue: 0.275)  // emerald-800
            case .rose: Color(red: 0.533, green: 0.075, blue: 0.216)     // rose-900
            }
        }
    }

    enum Size {
        case small, regular, large

        var height: CGFloat { switch self { case .small: 28; case .regular: 32; case .large: 38 } }
        var padding: CGFloat { switch self { case .small: 12; case .regular: 16; case .large: 22 } }
        var font: Font {
            switch self {
            case .large: .system(.body, weight: .semibold)
            default: .system(.callout, weight: .semibold)
            }
        }
    }

    var tint: Tint = .light
    var size: Size = .regular

    func makeBody(configuration: Configuration) -> some View {
        RichButton(configuration: configuration, tint: tint, size: size)
    }

    private struct RichButton: View {
        let configuration: Configuration
        let tint: Tint
        let size: Size
        @State private var hovering = false
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 8, style: .continuous)

            configuration.label
                .lineLimit(1)
                .fixedSize()                                    // a tight row never squeezes the label away
                .font(size.font)
                .tracking(-0.2)
                .foregroundStyle(tint.text)
                .shadow(color: tint.textShadow, radius: 0, y: 1)          // engraved text
                .padding(.horizontal, size.padding)
                .frame(height: size.height)
                .background {
                    shape.fill(LinearGradient(colors: [tint.top, tint.bottom],
                                              startPoint: .top, endPoint: .bottom))
                }
                .overlay {
                    // inset highlight: 1px white line along the top inner edge
                    shape.inset(by: 0.5)
                        .stroke(LinearGradient(colors: [.white.opacity(0.25), .clear],
                                               startPoint: .top, endPoint: .center),
                                lineWidth: 1)
                }
                .clipShape(shape)
                .shadow(color: Color(red: 0.035, green: 0.035, blue: 0.043).opacity(0.35), radius: 4, y: 3)
                .brightness(!enabled ? 0 : configuration.isPressed ? -0.05 : hovering ? 0.06 : 0)
                .saturation(enabled ? 1 : 0.3)
                .opacity(enabled ? 1 : 0.4)                    // disabled: dimmed and flat
                .animation(.easeOut(duration: 0.2), value: hovering)
                .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
                .onHover { hovering = $0 }
                .contentShape(shape)
        }
    }
}

extension ButtonStyle where Self == RichButtonStyle {
    static func rich(_ tint: RichButtonStyle.Tint = .light, size: RichButtonStyle.Size = .regular) -> RichButtonStyle {
        RichButtonStyle(tint: tint, size: size)
    }
}
