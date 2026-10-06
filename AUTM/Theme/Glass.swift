import SwiftUI

/// Shared dark-glass tokens (Settings and the notch hub): dark glass, spell.sh-style depth (vertical gradients,
/// a lit 1px top edge, soft shadows, engraved text), tight tracking, no hard borders.
enum Glass {
    /// The accent chosen in Settings › Appearance (emerald by default).
    static var accent: Color { Appearance.shared.accent.color }
    static var accentDeep: Color { Appearance.shared.accent.color.blend(.black, 0.2) }
    static let text = Color.white.opacity(0.92)
    static let muted = Color.white.opacity(0.52)
    static let faint = Color.white.opacity(0.32)
    static let rose = Color(red: 0.957, green: 0.247, blue: 0.369)          // rose-500
    static let amber = Color(red: 0.961, green: 0.620, blue: 0.043)         // amber-500
    static let hairline = Color.white.opacity(0.07)
    static let cardTop = Color.white.opacity(0.065)
    static let cardBottom = Color.white.opacity(0.035)
}

extension View {
    /// Frosted card: faint vertical gradient, lit top edge, soft drop shadow.
    func glassCard(radius: CGFloat = 14) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return self
            .background(shape.fill(LinearGradient(colors: [Glass.cardTop, Glass.cardBottom],
                                                  startPoint: .top, endPoint: .bottom)))
            .overlay(shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.14), .white.opacity(0.03)],
                                                       startPoint: .top, endPoint: .bottom), lineWidth: 1))
            .clipShape(shape)
            .shadow(color: .black.opacity(0.25), radius: 10, y: 6)
    }
}
