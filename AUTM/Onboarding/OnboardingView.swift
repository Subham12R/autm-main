import SwiftUI

/// First-run setup: every permission with live status and a deep link to the right Settings pane.
struct OnboardingView: View {
    let center: PermissionCenter
    let voice: VoiceSettings
    let onDone: () -> Void
    let onRelaunch: () -> Void

    var body: some View {
        let ready = center.allRequiredGranted

        VStack(spacing: 22) {
            VStack(spacing: 10) {
                BlobView(style: AgentStyle.all[0], size: 64, state: ready ? .happy : .idle)
                Text("Autm")
                    .font(.system(.subheadline, weight: .semibold))
                    .tracking(-0.2)
                    .foregroundStyle(Theme.textMuted)
                    .padding(.top, 4)
                Text(ready ? "Good to go." : "Your Mac, on autopilot.")
                    .font(.system(size: 28, weight: .bold))
                    .tracking(-0.6)
                    .foregroundStyle(LinearGradient(colors: [.white, .white.opacity(0.7)],
                                                    startPoint: .top, endPoint: .bottom))
                    .contentTransition(.opacity)
                Text(ready
                     ? "Autm lives in your notch now. Hover it any time, or just ask."
                     : "Say it once and Autm clicks, types and finds its way through your apps. Flip a few switches and you're off. It all stays on this Mac.")
                    .font(.system(.body))
                    .tracking(-0.25)
                    .foregroundStyle(Theme.textMuted)
                    .multilineTextAlignment(.center)
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: 420)
                    .contentTransition(.opacity)
            }
            .animation(Theme.open, value: ready)

            VStack(spacing: 10) {
                ForEach(Permission.relevant) { p in
                    PermissionRow(permission: p, status: center.status(p)) { center.request(p) }
                }
                WakeWordRow(settings: voice, micAllowed: center.status(.microphone) == .granted)
            }

            HStack(spacing: 12) {
                if center.requestedScreenRecording && center.status(.screenRecording) != .granted {
                    Text("Turned on Screen Recording? macOS applies it after a relaunch.")
                        .font(.system(.caption))
                        .tracking(-0.05)
                        .foregroundStyle(Theme.textMuted)
                    Button("Relaunch", action: onRelaunch)
                        .buttonStyle(.rich(.zinc, size: .small))
                }
                Spacer()
                Button(ready ? "Let's go" : "Later", action: onDone)
                    .buttonStyle(.rich(ready ? .light : .zinc, size: .large))
                    .keyboardShortcut(.defaultAction)
            }
        }
        .padding(.horizontal, 28)
        .padding(.top, 36)
        .padding(.bottom, 24)
        .frame(width: 560)
        .background {
            ZStack {
                Theme.notchBlack
                // animated shader gradient rising from the bottom edge
                AuroraGradient(intensity: center.allRequiredGranted ? 1.15 : 0.9)
                    .frame(height: 420)
                    .frame(maxHeight: .infinity, alignment: .bottom)
            }
        }
        .environment(\.colorScheme, .dark)
    }
}

#Preview {
    OnboardingView(center: PermissionCenter(), voice: VoiceSettings(), onDone: {}, onRelaunch: {})
}
