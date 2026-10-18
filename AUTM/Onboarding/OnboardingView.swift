import SwiftUI

/// First run, one step at a time (like VoiceOS): what Autm is, the permissions it needs, how it hears
/// you, what writes for it, which apps it can reach, and what to say first. Every step after the
/// permissions can be skipped and changed later in Settings.
struct OnboardingView: View {
    let center: PermissionCenter
    @Bindable var voice: VoiceSettings
    let settings: SettingsModel
    let onDone: () -> Void
    let onRelaunch: () -> Void

    enum Step: Int, CaseIterable { case welcome, permissions, hearing, writing, apps, ready }
    @State private var step: Step = .welcome

    var body: some View {
        VStack(spacing: 0) {
            dots.padding(.bottom, 18)
            Group {
                switch step {
                case .welcome: WelcomeStep()
                case .permissions: PermissionsStep(center: center, voice: voice, onRelaunch: onRelaunch)
                case .hearing: HearingStep(voice: voice)
                case .writing: WritingStep()
                case .apps: AppsStep(settings: settings)
                case .ready: ReadyStep()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .id(step)
            .transition(.asymmetric(insertion: .opacity.combined(with: .offset(x: 18)), removal: .opacity))
            footer.padding(.top, 16)
        }
        .animation(Theme.open, value: step)
        .padding(.horizontal, 28)
        .padding(.top, 34)
        .padding(.bottom, 24)
        .frame(width: 560, height: 640)
        .background {
            ZStack {
                Theme.notchBlack
                AuroraGradient(intensity: step == .ready ? 1.15 : 0.9)
                    .frame(height: 420)
                    .frame(maxHeight: .infinity, alignment: .bottom)
            }
        }
        .environment(\.colorScheme, .dark)
    }

    private var dots: some View {
        HStack(spacing: 6) {
            ForEach(Step.allCases, id: \.self) { s in
                Capsule().fill(.white.opacity(s == step ? 0.9 : s.rawValue < step.rawValue ? 0.45 : 0.15))
                    .frame(width: s == step ? 18 : 6, height: 6)
            }
        }
    }

    private var footer: some View {
        HStack(spacing: 12) {
            if step != .welcome {
                Button("Back") { move(-1) }.buttonStyle(.rich(.zinc, size: .small))
            }
            Spacer()
            switch step {
            case .welcome:
                Button("Get started") { move(1) }.buttonStyle(.rich(.light, size: .large)).keyboardShortcut(.defaultAction)
            case .permissions:
                let ready = center.allRequiredGranted
                Button(ready ? "Continue" : "Later", action: ready ? { move(1) } : onDone)
                    .buttonStyle(.rich(ready ? .light : .zinc, size: .large)).keyboardShortcut(.defaultAction)
            case .ready:
                Button("Let's go", action: onDone).buttonStyle(.rich(.light, size: .large)).keyboardShortcut(.defaultAction)
            default:
                Button("Skip") { move(1) }.buttonStyle(.rich(.zinc, size: .small))
                Button("Continue") { move(1) }.buttonStyle(.rich(.light, size: .large)).keyboardShortcut(.defaultAction)
            }
        }
    }

    private func move(_ by: Int) {
        step = Step(rawValue: step.rawValue + by) ?? step
    }
}

// MARK: pieces

/// Title and a line under it, at the top of each step.
private struct StepHeader: View {
    let title: String
    let detail: String

    var body: some View {
        VStack(spacing: 8) {
            Text(title)
                .font(.system(size: 26, weight: .bold)).tracking(-0.6)
                .foregroundStyle(LinearGradient(colors: [.white, .white.opacity(0.7)], startPoint: .top, endPoint: .bottom))
            Text(detail)
                .font(.system(.body)).tracking(-0.25)
                .foregroundStyle(Theme.textMuted)
                .multilineTextAlignment(.center).lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 440)
        }
        .padding(.bottom, 18)
    }
}

/// A row in the onboarding's own style: glass tile, title, line, and whatever goes on the right.
struct OnboardingCard<Trailing: View>: View {
    let symbol: String
    let title: String
    let detail: String
    var selected = false
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(spacing: 14) {
            GlassTile(size: 40) {
                Image(systemName: symbol).font(.system(size: 17, weight: .medium)).foregroundStyle(Theme.textPrimary)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(.body, weight: .semibold)).tracking(-0.25).foregroundStyle(Theme.textPrimary)
                Text(detail).font(.system(.callout)).tracking(-0.15).foregroundStyle(Theme.textMuted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 12)
            trailing
        }
        .padding(14)
        .background {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(.white.opacity(selected ? 0.11 : 0.06))
                .strokeBorder(.white.opacity(selected ? 0.28 : 0.08), lineWidth: 1)
        }
    }
}

private struct Check: View {
    let on: Bool
    var body: some View {
        Image(systemName: on ? "checkmark.circle.fill" : "circle")
            .font(.system(size: 18, weight: .medium))
            .foregroundStyle(on ? Theme.granted : Theme.textMuted.opacity(0.6))
    }
}

// MARK: steps

private struct WelcomeStep: View {
    var body: some View {
        VStack(spacing: 22) {
            Spacer(minLength: 20)
            BlobView(size: 84, state: .happy)
            StepHeader(title: "Your Mac, on autopilot.",
                       detail: "Hold ⌥Space and say it. Autm opens apps, clicks and types for you, answers out loud, and writes where your cursor is. Decisions and dictation stay on this Mac.")
            VStack(alignment: .leading, spacing: 10) {
                Label("\u{201C}Play Arijit Singh on Spotify\u{201D}", systemImage: "music.note")
                Label("\u{201C}Email Priya that the report is ready\u{201D}", systemImage: "envelope")
                Label("\u{201C}Close my browser\u{201D}", systemImage: "xmark.app")
            }
            .font(.system(.callout)).foregroundStyle(Theme.textPrimary.opacity(0.85))
            Spacer()
        }
    }
}

private struct PermissionsStep: View {
    let center: PermissionCenter
    let voice: VoiceSettings
    let onRelaunch: () -> Void

    var body: some View {
        VStack(spacing: 10) {
            StepHeader(title: center.allRequiredGranted ? "All set." : "A few switches.",
                       detail: "Autm needs these to hear you and work your apps. Each opens the right place in System Settings.")
            ForEach(Permission.relevant) { p in
                PermissionRow(permission: p, status: center.status(p)) { center.request(p) }
            }
            WakeWordRow(settings: voice, micAllowed: center.status(.microphone) == .granted)
            if center.requestedScreenRecording && center.status(.screenRecording) != .granted {
                HStack {
                    Text("Turned on Screen Recording? macOS applies it after a relaunch.")
                        .font(.system(.caption)).foregroundStyle(Theme.textMuted)
                    Spacer()
                    Button("Relaunch", action: onRelaunch).buttonStyle(.rich(.zinc, size: .small))
                }
            }
        }
    }
}

private struct HearingStep: View {
    @Bindable var voice: VoiceSettings

    private let languages: [SpeechLanguage] = [.auto, .en, .enIN, .hinglish, .hi]

    var body: some View {
        VStack(spacing: 10) {
            StepHeader(title: "How do you speak?",
                       detail: "Autm listens on this Mac with Parakeet and Whisper. Pick what you speak most; it changes nothing else.")
            ForEach(languages) { l in
                Button { voice.language = l; voice.hearing = .local } label: {
                    OnboardingCard(symbol: symbol(l), title: l.title, detail: detail(l), selected: voice.language == l) {
                        Check(on: voice.language == l)
                    }
                }
                .buttonStyle(.plain)
            }
            Text("More languages (Bengali, Tamil, Telugu, Marathi…) are in Settings › Dictation.")
                .font(.system(.caption)).foregroundStyle(Theme.textMuted).padding(.top, 4)
        }
    }

    private func symbol(_ l: SpeechLanguage) -> String {
        switch l {
        case .auto: "globe"
        case .hinglish: "character.bubble"
        case .hi: "character.textbox"
        default: "text.bubble"
        }
    }

    private func detail(_ l: SpeechLanguage) -> String {
        switch l {
        case .auto: "Detected as you speak"
        case .en: "Parakeet: the fastest"
        case .enIN: "Indian accents, names and places, with Whisper"
        case .hinglish: "Hindi and English mixed, typed in Roman letters"
        case .hi: "Typed in Devanagari"
        default: "Whisper"
        }
    }
}

private struct WritingStep: View {
    @Bindable private var models = ModelSettings.shared

    private struct Option: Identifiable {
        let preset: TextPreset, symbol: String, command: String, detail: String
        var id: String { preset.rawValue }
    }

    private let options = [
        Option(preset: .claudeCLI, symbol: "sparkle", command: "claude", detail: "Uses the Claude Code you're signed in to, on your plan"),
        Option(preset: .codexCLI, symbol: "bubble.left.and.text.bubble.right", command: "codex", detail: "Uses the Codex you're signed in to, on your ChatGPT plan"),
        Option(preset: .geminiCLI, symbol: "g.circle", command: "gemini", detail: "Uses the Gemini CLI you're signed in to"),
    ]

    var body: some View {
        VStack(spacing: 10) {
            StepHeader(title: "What writes for you?",
                       detail: "Replies, emails and answers come from a model you already pay for. Only the text of your request goes to it, never a screenshot. Clef still decides on this Mac.")
            ForEach(options) { o in
                let found = Self.installed(o.command)
                Button { models.writer = ModelSettings.Choice(preset: o.preset) } label: {
                    OnboardingCard(symbol: o.symbol, title: o.preset.title,
                                   detail: found ? o.detail : "Not installed on this Mac yet", selected: models.writer.preset == o.preset) {
                        Check(on: models.writer.preset == o.preset)
                    }
                }
                .buttonStyle(.plain)
                .disabled(!found)
                .opacity(found ? 1 : 0.55)
            }
            OnboardingCard(symbol: "key", title: "An API key", detail: "Claude, OpenAI, Gemini or Groq: add it in Settings › Models. Fastest, and it can also see the screen.") {
                EmptyView()
            }
        }
    }

    /// The command line is on this Mac (Homebrew, npm or the installer's usual places).
    static func installed(_ command: String) -> Bool {
        let home = NSHomeDirectory()
        return ["/opt/homebrew/bin", "/usr/local/bin", "\(home)/.local/bin", "\(home)/.npm-global/bin", "\(home)/.claude/local"]
            .contains { FileManager.default.isExecutableFile(atPath: "\($0)/\(command)") }
    }
}

private struct AppsStep: View {
    let settings: SettingsModel
    @State private var key = ""

    var body: some View {
        VStack(spacing: 10) {
            StepHeader(title: "Connect your apps.",
                       detail: "Gmail, Outlook and Slack connect through one free Composio key (composio.dev). Apple Mail already works. Nothing is sent without your OK.")
            OnboardingCard(symbol: "key.fill", title: "Composio key",
                           detail: Secrets.has(ModelSettings.composioAccount) ? "Saved in your Keychain" : "Paste it here, or add it later in Settings › Connectors") {
                HStack(spacing: 6) {
                    SecureField("Key", text: $key).textFieldStyle(.roundedBorder).frame(width: 130).onSubmit(save)
                    Button("Save", action: save).buttonStyle(.rich(.zinc, size: .small)).disabled(key.isEmpty)
                }
            }
            ForEach(settings.info?.connectors ?? [], id: \.slug) { c in
                OnboardingCard(symbol: ConnectorsPage.symbol(c.slug), title: c.name, detail: c.detail ?? "") {
                    switch c.status {
                    case "connected": Check(on: true)
                    case "off": Button("Connect") { settings.perform(.connectApp, name: c.slug) }.buttonStyle(.rich(.light, size: .small))
                    case "connecting": Button("Check") { settings.refresh() }.buttonStyle(.rich(.zinc, size: .small))
                    case "on_mac": Check(on: true)
                    default: EmptyView()
                    }
                }
            }
        }
        .onAppear { settings.refresh() }
    }

    private func save() {
        guard !key.isEmpty else { return }
        Secrets.set(ModelSettings.composioAccount, key.trimmingCharacters(in: .whitespacesAndNewlines))
        key = ""
        ModelSettings.shared.onChange?()
        Task { try? await Task.sleep(for: .milliseconds(400)); settings.refresh() }
    }
}

private struct ReadyStep: View {
    var body: some View {
        VStack(spacing: 18) {
            Spacer(minLength: 10)
            BlobView(size: 72, state: .happy)
            StepHeader(title: "Good to go.",
                       detail: "Autm lives in your notch. Hold ⌥Space and talk, or hover the notch. Try one of these first:")
            VStack(spacing: 10) {
                OnboardingCard(symbol: "calendar", title: "\u{201C}Show my calendar\u{201D}", detail: "Your day, in the notch") { EmptyView() }
                OnboardingCard(symbol: "envelope.fill", title: "\u{201C}Check my mail\u{201D}", detail: "Reads your newest unread email") { EmptyView() }
                OnboardingCard(symbol: "text.cursor", title: "Hold ⌃⌥Space in any text box", detail: "Dictation: what you say is typed, names spelled the way the screen spells them") { EmptyView() }
            }
            Spacer()
        }
    }
}

#Preview {
    OnboardingView(center: PermissionCenter(), voice: VoiceSettings(), settings: SettingsModel(), onDone: {}, onRelaunch: {})
}
