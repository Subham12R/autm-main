import SwiftUI

/// Settings › Voice › Hearing: which engine turns your speech into text.
struct HearingSection: View {
    @Bindable var voice: VoiceSettings
    let model: SettingsModel
    @Bindable private var choices = ModelSettings.shared
    @State private var key = ""
    @State private var result: ProviderResult?
    @State private var testing = false

    var body: some View {
        GlassSection(title: "Hearing", footer: footer) {
            GlassRow(title: "Speech to text", symbol: voice.hearing.onDevice ? "laptopcomputer" : "cloud") {
                Picker("", selection: $voice.hearing) {
                    Section("On this Mac") { ForEach(SpeechEngine.allCases.filter(\.onDevice)) { Text($0.title).tag($0) } }
                    Section("Cloud") { ForEach(SpeechEngine.allCases.filter { !$0.onDevice }) { Text($0.title).tag($0) } }
                }
                .labelsHidden().frame(width: 220)
                .onChange(of: voice.hearing) { _, _ in result = nil; key = "" }
            }
            RowDivider()
            GlassRow(title: voice.hearing.title, detail: voice.hearing.detail) { EmptyView() }
            RowDivider()
            LanguageRow(voice: voice)
            RowDivider()
            GlassRow(title: "Wake word", detail: WakeEngine.detail(voice.wakeEngine)) {
                Picker("", selection: $voice.wakeEngine) {
                    ForEach(WakeEngine.allCases) { e in
                        Text(e.title).tag(e).selectionDisabled(e == .whistle && !WakeEngine.whistleReady)
                    }
                }
                .labelsHidden().frame(width: 160)
            }
            if voice.hearing.needsKey {
                RowDivider()
                GlassRow(title: "API key", detail: Secrets.has(account) ? "Saved in your Keychain" : "Kept in your Keychain") {
                    HStack(spacing: 6) {
                        SecureField("Paste your key", text: $key).textFieldStyle(.roundedBorder).frame(width: 200).onSubmit(save)
                        Button("Save", action: save).buttonStyle(.rich(.zinc, size: .small)).disabled(key.isEmpty)
                    }
                }
                RowDivider()
                GlassRow(title: "Model", detail: "Leave empty for the engine's default") {
                    TextField("default", text: Binding(get: { choices.hearingModel[voice.hearing.rawValue] ?? "" },
                                                      set: { choices.hearingModel[voice.hearing.rawValue] = $0 }))
                        .textFieldStyle(.roundedBorder).frame(width: 200)
                }
            }
            if !voice.hearing.live {
                RowDivider()
                GlassRow(title: "Fall back to Apple Speech",
                         detail: voice.hearing == .whistle ? "When this engine fails or is unsure, use Apple's words"
                                                           : "When this engine fails, use Apple's words") {
                    Toggle("", isOn: $voice.fallbackToApple).toggleStyle(GlassToggleStyle())
                }
                if voice.fallbackToApple && voice.hearing == .whistle {
                    RowDivider()
                    GlassRow(title: "Unsure below", detail: "\(Int(voice.fallbackFloor * 100))% sure: Apple's words win") {
                        Slider(value: $voice.fallbackFloor, in: 0.3...0.9, step: 0.05).frame(width: 150)
                    }
                }
                RowDivider()
                GlassRow(title: "Test", detail: result?.message ?? (voice.hearing.onDevice ? "The first test downloads the model" : nil)) {
                    Button(testing ? "Testing…" : "Test") { test() }
                        .buttonStyle(.rich(result?.ok == false ? .rose : .zinc, size: .small)).disabled(testing)
                }
            }
        }
    }

    private var account: String { "speech.\(voice.hearing.rawValue)" }

    private var footer: String {
        if voice.hearing.live { return "Words appear as you speak. The teleprompter always uses Apple Speech, on this Mac." }
        return voice.hearing.onDevice
            ? "You still see Apple's live words while you talk; when you stop, this engine's text replaces them. Nothing leaves your Mac."
            : "When you stop talking, the recording goes to this provider to be written down; then it's deleted."
    }

    private func save() {
        Secrets.set(account, key)
        key = ""
    }

    private func test() {
        if !key.isEmpty { save() }
        testing = true
        let p = choices.hearingProvider(voice.hearing)
        Task {
            result = await model.test(p, area: "hearing")
            testing = false
        }
    }
}

/// Settings › Voice › Voice engine: who speaks when Autm talks back.
struct VoiceEngineSection: View {
    let model: SettingsModel
    let onPreview: () -> Void
    @Bindable private var choices = ModelSettings.shared
    @State private var key = ""
    @State private var result: ProviderResult?
    @State private var testing = false

    var body: some View {
        GlassSection(title: "Voice engine", footer: choices.voiceEngine.onDevice
                     ? "On this Mac. Piper uses very little: a small voice on the CPU, so it never slows the models."
                     : "What Autm says is sent to this provider to be spoken.") {
            GlassRow(title: "Engine", detail: choices.voiceEngine.detail) {
                Picker("", selection: $choices.voiceEngine) {
                    ForEach(VoiceEngine.allCases) { Text($0.title).tag($0) }
                }
                .labelsHidden().frame(width: 180)
                .onChange(of: choices.voiceEngine) { _, e in choices.voiceID = e.voices.first ?? ""; result = nil }
            }
            if !choices.voiceEngine.voices.isEmpty {
                RowDivider()
                GlassRow(title: "Voice") {
                    Picker("", selection: $choices.voiceID) {
                        ForEach(choices.voiceEngine.voices, id: \.self) { Text($0).tag($0) }
                    }
                    .labelsHidden().frame(width: 220)
                }
            } else if choices.voiceEngine == .elevenlabs || choices.voiceEngine == .cartesia {
                RowDivider()
                GlassRow(title: "Voice ID", detail: "From your \(choices.voiceEngine.title) voice library") {
                    TextField("default voice", text: $choices.voiceID).textFieldStyle(.roundedBorder).frame(width: 220)
                }
            }
            if !choices.voiceEngine.onDevice {
                RowDivider()
                GlassRow(title: "API key", detail: Secrets.has(account) ? "Saved in your Keychain" : "Kept in your Keychain") {
                    HStack(spacing: 6) {
                        SecureField("Paste your key", text: $key).textFieldStyle(.roundedBorder).frame(width: 200)
                        Button("Save") { Secrets.set(account, key); key = "" }
                            .buttonStyle(.rich(.zinc, size: .small)).disabled(key.isEmpty)
                    }
                }
            }
            if choices.voiceEngine != .apple {
                RowDivider()
                GlassRow(title: "Test", detail: result?.message ?? (choices.voiceEngine.onDevice ? "The first test downloads the voice" : nil)) {
                    HStack(spacing: 6) {
                        Button(testing ? "Testing…" : "Test") { test() }
                            .buttonStyle(.rich(result?.ok == false ? .rose : .zinc, size: .small)).disabled(testing)
                        Button("Play") { onPreview() }.buttonStyle(.rich(.zinc, size: .small))
                    }
                }
            }
        }
    }

    private var account: String { "voice.\(choices.voiceEngine.rawValue)" }

    private func test() {
        if !key.isEmpty { Secrets.set(account, key); key = "" }
        testing = true
        let p = choices.voiceProvider()
        Task {
            result = await model.test(p, area: "voice")
            testing = false
        }
    }
}


/// The language you speak, shared by Hearing and Dictation.
struct LanguageRow: View {
    @Bindable var voice: VoiceSettings

    var body: some View {
        GlassRow(title: "Language", detail: detail, symbol: "globe") {
            Picker("", selection: $voice.language) {
                ForEach(SpeechLanguage.allCases) { Text($0.title).tag($0) }
            }
            .labelsHidden().frame(width: 220)
        }
    }

    private var detail: String {
        switch voice.language {
        case .auto: "Detected as you speak"
        case .enIN: "Indian accents, names and places: Whisper on this Mac"
        case .hinglish: "Hindi and English mixed, typed in Roman letters"
        case .en: "Parakeet on this Mac: the fastest"
        default: "Whisper on this Mac"
        }
    }
}
