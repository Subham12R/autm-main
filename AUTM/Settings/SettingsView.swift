import SwiftUI

struct SettingsView: View {
    @Bindable var model: SettingsModel
    @Bindable var voice: VoiceSettings

    var body: some View {
        VStack(spacing: 0) {
            TabView {
                GeneralTab(model: model, voice: voice).tabItem { Label("General", systemImage: "gearshape") }
                ModelsTab(model: model).tabItem { Label("Models", systemImage: "cpu") }
                SkillsTab(model: model).tabItem { Label("Skills", systemImage: "graduationcap") }
                PrivacyTab(model: model).tabItem { Label("Privacy", systemImage: "hand.raised") }
                AboutTab(model: model).tabItem { Label("About", systemImage: "info.circle") }
            }
            if let message = model.message {
                Text(message)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .padding(.vertical, 8)
                    .frame(maxWidth: .infinity)
                    .background(.bar)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .animation(.easeOut(duration: 0.2), value: model.message)
        .frame(minWidth: 520, minHeight: 420)
    }
}

// MARK: General

private struct GeneralTab: View {
    @Bindable var model: SettingsModel
    @Bindable var voice: VoiceSettings

    var body: some View {
        Form {
            Section {
                Toggle("Launch Autm at login", isOn: Binding(get: { model.launchAtLogin },
                                                             set: { model.setLaunchAtLogin($0) }))
            }
            Section("Voice") {
                Toggle("Listen for “Hey Autm”", isOn: $voice.wakeWordEnabled)
                Toggle("Pause all listening", isOn: $voice.paused)
            }
            Section("Shortcuts") {
                LabeledContent("Talk (hold)", value: "⌥ Space")
                LabeledContent("Stop the current task", value: "⌥ Esc")
                LabeledContent("Stop everything", value: "⌥ ⇧ Esc")
            }
        }
        .formStyle(.grouped)
    }
}

// MARK: Models

private struct ModelsTab: View {
    @Bindable var model: SettingsModel
    @State private var confirmRemove = false

    var body: some View {
        Form {
            Section {
                ForEach(model.info?.models ?? [], id: \.repo) { m in
                    LabeledContent {
                        VStack(alignment: .trailing, spacing: 2) {
                            Text(m.sizeBytes > 0 ? ByteCountFormatter.string(fromByteCount: Int64(m.sizeBytes), countStyle: .file)
                                                 : "Not downloaded")
                            Text(m.loaded ? "In memory" : "Not loaded").font(.caption).foregroundStyle(.secondary)
                        }
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(m.name)
                            Text(m.name == "Laya" ? "Decides and clicks" : "Writes text, loaded only when needed")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                if model.info == nil { ProgressView().frame(maxWidth: .infinity) }
            } footer: {
                Text("Models run on this Mac and are downloaded from Hugging Face on first use.")
            }
            Section("Training") {
                LabeledContent("Laya in use", value: model.info?.trainingVersion ?? "Original")
                if let versions = model.info?.trainingVersions, !versions.isEmpty {
                    LabeledContent("Trained versions", value: versions.joined(separator: ", "))
                }
                Button("Roll back to the previous version") { model.perform(.rollbackTraining) }
                    .disabled(model.info?.trainingVersion == nil || model.busy)
            }
            Section {
                Button("Remove Gemma’s download…", role: .destructive) { confirmRemove = true }
                    .disabled((model.info?.models.first { $0.name == "Gemma" }?.sizeBytes ?? 0) == 0 || model.busy)
            } footer: {
                Text("Frees disk space. Gemma downloads again the next time Autm needs to write something.")
            }
        }
        .formStyle(.grouped)
        .confirmationDialog("Remove Gemma’s download?", isPresented: $confirmRemove) {
            Button("Remove", role: .destructive) { model.perform(.removeGemma) }
        }
    }
}

// MARK: Skills

private struct SkillsTab: View {
    @Bindable var model: SettingsModel
    @State private var deleting: String?

    var body: some View {
        Form {
            Section {
                let skills = model.info?.skills ?? []
                if skills.isEmpty {
                    Text("No skills yet. Say “Hey Autm, learn this”, show it once, then say “done”.")
                        .foregroundStyle(.secondary)
                }
                ForEach(skills, id: \.name) { s in
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(s.name).fontWeight(.medium)
                            Text(s.description).font(.callout).foregroundStyle(.secondary)
                            if let first = s.triggers.first {
                                Text("Say “\(first)”").font(.caption).foregroundStyle(.tertiary)
                            }
                        }
                        Spacer()
                        Button(role: .destructive) { deleting = s.name } label: { Image(systemName: "trash") }
                            .buttonStyle(.borderless)
                            .help("Delete this skill")
                    }
                }
            } footer: {
                Text("Skills you taught by demonstration. Deleting one also deletes its training examples.")
            }
        }
        .formStyle(.grouped)
        .confirmationDialog("Delete “\(deleting ?? "")”?", isPresented: Binding(get: { deleting != nil },
                                                                                set: { if !$0 { deleting = nil } })) {
            Button("Delete", role: .destructive) {
                if let name = deleting { model.perform(.deleteSkill, name: name) }
                deleting = nil
            }
        }
    }
}

// MARK: Privacy

private struct PrivacyTab: View {
    @Bindable var model: SettingsModel
    @State private var confirmForget = false
    @State private var confirmClear = false

    var body: some View {
        Form {
            Section {
                Toggle("Keep a decision log", isOn: Binding(get: { model.info?.decisionLog ?? true },
                                                            set: { model.perform(.setDecisionLog, value: $0) }))
                LabeledContent("Decisions recorded", value: "\(model.info?.decisionCount ?? 0)")
                Button("Clear the decision log…") { confirmClear = true }
                    .disabled((model.info?.decisionCount ?? 0) == 0)
            } footer: {
                Text("Which element Autm chose for each step and whether it worked, so “practice” can learn from your corrections. What you type in fields is never recorded, and secrets are masked.")
            }
            Section {
                Button("Forget everything Autm learned…", role: .destructive) { confirmForget = true }
                Button("Open the data folder") { model.openDataFolder() }
            } footer: {
                Text("Everything stays in \(model.info?.dataDir ?? "~/Library/Application Support/Autm"), readable only by you. Nothing is uploaded.")
            }
        }
        .formStyle(.grouped)
        .confirmationDialog("Clear the decision log?", isPresented: $confirmClear) {
            Button("Clear", role: .destructive) { model.perform(.clearDecisions) }
        }
        .confirmationDialog("Forget every taught skill and all training?", isPresented: $confirmForget) {
            Button("Forget everything", role: .destructive) { model.perform(.forgetLearning) }
        } message: {
            Text("Laya goes back to its original version. This can’t be undone.")
        }
    }
}

// MARK: About

private struct AboutTab: View {
    @Bindable var model: SettingsModel

    var body: some View {
        Form {
            Section {
                LabeledContent("Version", value: SettingsModel.version)
                LabeledContent("Build", value: SettingsModel.shortSHA)
                if SettingsModel.buildSHA != "dev" {
                    Link("See this build on GitHub",
                         destination: URL(string: "https://github.com/Subham12R/autm-main/releases/tag/build-\(SettingsModel.shortSHA)")!)
                }
            } footer: {
                Text("Autm runs entirely on this Mac: speech, Laya and Gemma included.")
            }
        }
        .formStyle(.grouped)
    }
}
