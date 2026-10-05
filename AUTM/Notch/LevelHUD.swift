import SwiftUI

/// The closed notch while the volume or brightness changes, in place of the macOS HUD: a little
/// taller, with a full-width bar under the hardware notch (drag it), and for volume the speaker and
/// microphone mute buttons on the right.
struct LevelBar: View {
    let level: NotchState.LevelHUD
    let state: NotchState

    var body: some View {
        VStack(spacing: 0) {
            Spacer().frame(height: state.collapsedSize.height)      // the hardware notch
            HStack(spacing: 10) {
                Image(systemName: symbol)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.9))
                    .contentTransition(.symbolEffect(.replace))
                    .frame(width: 20)
                Track(value: level.muted ? 0 : level.value) { MediaKeys.current?.set(level.kind, to: $0) }
                Text(level.muted ? "Off" : "\(Int((level.value * 100).rounded()))")
                    .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.white.opacity(0.75))
                    .frame(width: 26, alignment: .trailing)
                if level.kind == .volume {
                    Toggle(symbol: level.muted ? "speaker.slash.fill" : "speaker.fill", on: level.muted,
                           help: level.muted ? "Unmute" : "Mute") { MediaKeys.current?.toggleMute() }
                    if let mic = level.micMuted {
                        Toggle(symbol: mic ? "mic.slash.fill" : "mic.fill", on: mic,
                               help: mic ? "Turn the microphone back on" : "Mute the microphone") { MediaKeys.current?.toggleMic() }
                    }
                }
            }
            .padding(.horizontal, 16)
            .frame(height: NotchState.hudRow - 4)
            Spacer(minLength: 0)
        }
        .frame(width: state.restingSize.width, height: state.restingSize.height)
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

    /// The level, full width; click or drag anywhere on it.
    private struct Track: View {
        let value: Double
        let set: (Double) -> Void

        var body: some View {
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    Capsule().fill(.white.opacity(0.18))
                    Capsule().fill(.white).frame(width: max(6, g.size.width * value))
                }
                .frame(height: 6)
                .frame(maxHeight: .infinity)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 0).onChanged { d in
                    set(Double(d.location.x / max(1, g.size.width)))
                })
            }
            .frame(height: 22)
        }
    }

    private struct Toggle: View {
        let symbol: String
        let on: Bool
        let help: String
        let action: () -> Void

        var body: some View {
            Button(action: action) {
                Image(systemName: symbol)
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(on ? Color.black : .white.opacity(0.85))
                    .frame(width: 26, height: 26)
                    .background(Circle().fill(on ? Color.white : .white.opacity(0.12)))
            }
            .buttonStyle(.plain)
            .help(help)
        }
    }
}
