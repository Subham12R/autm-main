import SwiftUI

/// The closed notch while the volume or brightness changes: the icon in the left wing, the level in
/// the right, in place of the macOS HUD.
struct LevelBar: View {
    let level: NotchState.LevelHUD
    let state: NotchState

    var body: some View {
        let wing = Theme.wing + NotchState.hudExtra
        let notchWidth = state.collapsedSize.width - 2 * Theme.wing
        HStack(spacing: 0) {
            Image(systemName: symbol)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(.white.opacity(0.9))
                .contentTransition(.symbolEffect(.replace))
                .frame(width: wing)
            Spacer().frame(width: notchWidth)
            HStack(spacing: 8) {
                GeometryReader { g in
                    ZStack(alignment: .leading) {
                        Capsule().fill(.white.opacity(0.18))
                        Capsule().fill(.white)
                            .frame(width: max(4, g.size.width * (level.muted ? 0 : level.value)))
                    }
                }
                .frame(height: 5)
                Text(level.muted ? "Off" : "\(Int((level.value * 100).rounded()))")
                    .font(.system(size: 11, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.white.opacity(0.75))
                    .frame(width: 24, alignment: .trailing)
            }
            .padding(.horizontal, 12)
            .frame(width: wing)
        }
        .frame(width: state.restingSize.width, height: state.collapsedSize.height)
        .animation(.easeOut(duration: 0.12), value: level.value)
    }

    private var symbol: String {
        switch level.kind {
        case .brightness: return level.value < 0.35 ? "sun.min.fill" : "sun.max.fill"
        case .volume:
            if level.muted || level.value == 0 { return "speaker.slash.fill" }
            return level.value < 0.34 ? "speaker.wave.1.fill" : level.value < 0.67 ? "speaker.wave.2.fill" : "speaker.wave.3.fill"
        }
    }
}
