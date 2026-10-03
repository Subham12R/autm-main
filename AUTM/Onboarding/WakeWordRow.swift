import SwiftUI

/// Opt-in "Hey Autm" switch. Keeps the mic open while on, so it says so plainly.
struct WakeWordRow: View {
    @Bindable var settings: VoiceSettings
    let micAllowed: Bool

    var body: some View {
        HStack(spacing: 14) {
            GlassTile(size: 40) {
                Image(systemName: "waveform.badge.mic")
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(Theme.textPrimary)
            }

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text("Wake word")
                        .font(.system(.body, weight: .semibold))
                        .tracking(-0.25)
                        .foregroundStyle(Theme.textPrimary)
                    Text("Optional")
                        .font(.system(.caption2, weight: .medium))
                        .foregroundStyle(Theme.textMuted)
                        .padding(.horizontal, 6).padding(.vertical, 1.5)
                        .background(Capsule().fill(.white.opacity(0.08)))
                }
                Text(micAllowed
                     ? "Just say \u{201C}Hey Autm\u{201D}, no key needed. The mic stays on while this is on."
                     : "Allow the microphone first, then say \u{201C}Hey Autm\u{201D} instead of holding a key.")
                    .font(.system(.callout))
                    .tracking(-0.15)
                    .foregroundStyle(Theme.textMuted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: 12)

            Toggle("Wake word", isOn: $settings.wakeWordEnabled)
                .labelsHidden()
                .toggleStyle(.switch)
                .tint(Theme.granted)
                .disabled(!micAllowed)
        }
        .padding(14)
        .background {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(.white.opacity(0.06))
                .strokeBorder(.white.opacity(0.08), lineWidth: 1)
        }
    }
}
