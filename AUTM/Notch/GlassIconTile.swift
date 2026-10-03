import SwiftUI

/// App icon set in a glass tile.
struct GlassIconTile: View {
    let icon: NSImage
    var size: CGFloat = 52

    var body: some View {
        GlassTile(size: size) {
            Image(nsImage: icon)
                .resizable()
                .interpolation(.high)
                // macOS icons carry ~10% transparent margin, so this fills the tile edge to edge
                .frame(width: size * 0.96, height: size * 0.96)
                .shadow(color: .black.opacity(0.35), radius: 3, y: 1.5)
        }
    }
}
