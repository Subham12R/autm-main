import SwiftUI

/// Sound: every app playing right now, each with its own volume bar. Drag a bar to set it.
struct MixerWidget: View {
    let store: AppVolumeStore

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
                if store.unsupported {
                    HubEmpty(symbol: "speaker.wave.2", text: "Per-app volume needs macOS 14.2 or newer")
                } else if store.apps.isEmpty {
                    HubEmpty(symbol: "speaker.wave.2", text: "Apps playing sound show up here, each with its own volume")
                } else {
                    ScrollView(.vertical, showsIndicators: false) {
                        VStack(spacing: 8) {
                            ForEach(store.apps) { app in LevelRow(app: app) { store.set(app, level: $0) } }
                        }
                    }
                }
                if let e = store.lastError {
                    Text(e).font(.system(size: 11, weight: .medium)).foregroundStyle(Glass.rose)
                }
            }
        .task {                                     // apps start and stop playing: look again every 2 s
            while !Task.isCancelled {
                store.refresh()
                try? await Task.sleep(for: .seconds(2))
            }
        }
    }
}

private struct LevelRow: View {
    let app: AppVolumeStore.App
    let set: (Float) -> Void
    @State private var dragging: Float?

    var body: some View {
        let level = dragging ?? app.level
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(.white.opacity(0.08))
                Capsule().fill(.white.opacity(0.26))
                    .frame(width: max(44, g.size.width * CGFloat(level)))
                HStack(spacing: 10) {
                    Group {
                        if let icon = Self.icon(app.bundleID) {
                            Image(nsImage: icon).resizable()
                        } else {
                            Image(systemName: "app.fill").resizable().foregroundStyle(Glass.muted)
                        }
                    }
                    .frame(width: 22, height: 22)
                    Text(app.name).font(.system(size: 15, weight: .bold)).foregroundStyle(.white).lineLimit(1)
                    Spacer()
                    Text("\(Int((level * 100).rounded()))%")
                        .font(.system(size: 14, weight: .bold).monospacedDigit())
                        .foregroundStyle(.white.opacity(0.85))
                }
                .padding(.horizontal, 14)
            }
            .contentShape(Capsule())
            .gesture(DragGesture(minimumDistance: 0)
                .onChanged { v in
                    let x = Float(max(0, min(1, v.location.x / g.size.width)))
                    dragging = x
                    set(x)
                }
                .onEnded { _ in dragging = nil })
        }
        .frame(height: 42)
        .animation(.interactiveSpring, value: level)
    }

    private static func icon(_ bundleID: String) -> NSImage? {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else { return nil }
        return NSWorkspace.shared.icon(forFile: url.path)
    }
}
