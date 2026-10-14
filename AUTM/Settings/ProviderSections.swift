import SwiftUI

/// Settings › Models: which model writes and which sees the screen. Clef (Reflex) always stays here.
struct ProviderSection: View {
    let title: String
    let footer: String
    let area: String
    @Binding var choice: ModelSettings.Choice
    let model: SettingsModel
    @State private var key = ""
    @State private var result: ProviderResult?
    @State private var testing = false

    var body: some View {
        GlassSection(title: title, footer: footer) {
            GlassRow(title: "Provider", symbol: choice.preset == .onDevice ? "laptopcomputer" : "cloud") {
                Picker("", selection: $choice.preset) {
                    // the sign-in command lines write text only; screenshots stay with a model that sees
                    ForEach(TextPreset.allCases.filter { area == "writer" || !$0.isCLI }) { Text($0.title).tag($0) }
                }
                .labelsHidden().frame(width: 230)
                .onChange(of: choice.preset) { _, p in
                    choice.baseURL = ""
                    choice.model = ""
                    result = nil
                    key = ""
                    _ = p
                }
            }
            if choice.preset.isCLI {
                RowDivider()
                GlassRow(title: "Sign-in", detail: "Uses the command line you're signed in to on this Mac, on your plan. Your request leaves this Mac; screenshots don't.") {
                    EmptyView()
                }
            }
            if choice.preset != .onDevice {
                if !choice.preset.isCLI {
                    RowDivider()
                    GlassRow(title: "Address", detail: choice.preset.isLocalServer ? "Start the server first; Autm talks to it on this Mac" : nil) {
                        TextField(choice.preset.baseURL.isEmpty ? "https://…/v1" : choice.preset.baseURL, text: $choice.baseURL)
                            .textFieldStyle(.roundedBorder).frame(width: 260)
                    }
                }
                if choice.preset.needsKey {
                    RowDivider()
                    GlassRow(title: "API key", detail: Secrets.has(ModelSettings.keyAccount(choice.preset))
                             ? "Saved in your Keychain" : "Kept in your Keychain, never in files or logs") {
                        HStack(spacing: 6) {
                            SecureField("Paste your key", text: $key).textFieldStyle(.roundedBorder).frame(width: 200)
                                .onSubmit(saveKey)
                            Button("Save", action: saveKey).buttonStyle(.rich(.zinc, size: .small)).disabled(key.isEmpty)
                        }
                    }
                }
                RowDivider()
                GlassRow(title: "Model", detail: choice.model.isEmpty && !choice.preset.defaultModel.isEmpty
                         ? "Default: \(choice.preset.defaultModel)" : nil) {
                    HStack(spacing: 6) {
                        TextField(choice.preset.defaultModel.isEmpty ? "model name" : choice.preset.defaultModel, text: $choice.model)
                            .textFieldStyle(.roundedBorder).frame(width: 200)
                        if let models = result?.models, !models.isEmpty {
                            Menu("Pick") { ForEach(models.prefix(60), id: \.self) { m in Button(m) { choice.model = m } } }
                                .menuStyle(.borderlessButton).fixedSize()
                        }
                    }
                }
                RowDivider()
                GlassRow(title: "Test", detail: result?.message) {
                    Button(testing ? "Testing…" : "Test") { test() }
                        .buttonStyle(.rich(result?.ok == false ? .rose : .zinc, size: .small))
                        .disabled(testing)
                }
            }
        }
    }

    private func saveKey() {
        Secrets.set(ModelSettings.keyAccount(choice.preset), key)
        key = ""
        ModelSettings.shared.onChange?()
    }

    private func test() {
        if !key.isEmpty { saveKey() }
        testing = true
        let provider = ModelSettings.shared.provider(choice)
        Task {
            result = await model.test(provider, area: area)
            testing = false
        }
    }
}
