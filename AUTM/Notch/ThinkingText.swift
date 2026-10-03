import SwiftUI

/// Status text with cycling dots while `animated`.
struct ThinkingText: View {
    let base: String
    var animated = true

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.4)) { ctx in
            let n = animated ? Int(ctx.date.timeIntervalSinceReferenceDate / 0.4) % 4 : 0
            Text(base + String(repeating: ".", count: n))
        }
    }
}
