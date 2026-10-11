#if DEBUG
import SwiftUI

/// Every state side by side, plus an A -> B morph check. Open the preview in Xcode. Without a `style` it shows
/// the mascot chosen in Settings (the robot by default).
struct BlobDevBoard: View {
    var style: AgentStyle?

    @State private var from: BlobState = .idle
    @State private var to: BlobState = .alert
    @State private var showingB = false

    var body: some View {
        VStack(spacing: 20) {
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(96)), count: 4), spacing: 16) {
                ForEach(BlobState.allCases) { s in
                    VStack(spacing: 6) {
                        BlobView(style: style, size: 64, state: s)
                        Text(s.rawValue).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }

            Divider()

            HStack(spacing: 16) {
                Picker("A", selection: $from) { ForEach(BlobState.allCases) { Text($0.rawValue).tag($0) } }
                Picker("B", selection: $to) { ForEach(BlobState.allCases) { Text($0.rawValue).tag($0) } }
                Button(showingB ? "Morph to A" : "Morph to B") { showingB.toggle() }
            }
            .frame(width: 380)

            HStack(spacing: 32) {
                BlobView(style: style, size: 120, state: showingB ? to : from)
                BlobView(style: style, size: 20, state: showingB ? to : from)   // notch size
            }
        }
        .padding(24)
        .background(.black)
        .environment(\.colorScheme, .dark)
    }
}

#Preview("Blob dev board") {
    BlobDevBoard()
}
#endif
