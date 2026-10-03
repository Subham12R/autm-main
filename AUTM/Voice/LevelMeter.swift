import SwiftUI

/// Mic level as a row of capsules. Middle bars reach highest; a little shimmer keeps it alive.
struct LevelMeter: View {
    var level: Double            // 0...1
    var bars = 5
    var height: CGFloat = 16
    var barWidth: CGFloat = 3

    private static let profile: [Double] = [0.55, 0.8, 1.0, 0.8, 0.55]

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30)) { ctx in
            let t = ctx.date.timeIntervalSinceReferenceDate
            HStack(spacing: barWidth * 0.8) {
                ForEach(0..<bars, id: \.self) { i in
                    let shimmer = 0.65 + 0.35 * sin(t * 11 + Double(i) * 1.7)
                    let shape = Self.profile[i % Self.profile.count]
                    let h = max(0.18, min(1, level * shape * shimmer + 0.08))
                    Capsule()
                        .fill(Theme.textPrimary)
                        .frame(width: barWidth, height: height * h)
                }
            }
            .frame(height: height)
            .animation(.easeOut(duration: 0.08), value: level)
        }
    }
}
