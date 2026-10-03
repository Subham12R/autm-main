import SwiftUI

/// Frosted glass tile: soft fill, lit top edge. Holds an app icon, a symbol, anything.
struct GlassTile<Content: View>: View {
    var size: CGFloat = 52
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: size * 0.28, style: .continuous)

        content
            .frame(width: size, height: size)
            .background {
                ZStack {
                    shape.fill(.ultraThinMaterial)
                    shape.fill(LinearGradient(colors: [.white.opacity(0.16), .white.opacity(0.03)],
                                              startPoint: .top, endPoint: .bottom))
                }
            }
            .overlay {
                shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.45), .white.opacity(0.06)],
                                                  startPoint: .top, endPoint: .bottom),
                                   lineWidth: 1)
            }
            .clipShape(shape)
            .environment(\.colorScheme, .dark)
    }
}
