import AppKit
import AVFoundation
import SwiftUI
import UniformTypeIdentifiers

// MARK: Dictionary

struct DictionaryPage: View {
    @Bindable var voice: VoiceSettings
    @Bindable private var store = DictionaryStore.shared
    @State private var filter: Filter = .all
    @State private var search = ""
    @State private var adding: DictionaryStore.Entry.Kind?
    @State private var first = ""
    @State private var second = ""
    @State private var training = false

    enum Filter: String, CaseIterable { case all = "All", terms = "Terms", corrections = "Corrections" }

    var body: some View {
        HStack(spacing: 8) {
            GlassSegments(options: Filter.allCases, title: \.rawValue, selection: $filter)
            Spacer(minLength: 8)
            Button { training = true } label: { Label("Train Word…", systemImage: "mic.badge.plus") }
                .buttonStyle(.rich(.zinc, size: .small)).fixedSize()
            Button { adding = .correction; first = ""; second = "" } label: { Label("Correction", systemImage: "plus") }
                .buttonStyle(.rich(.zinc, size: .small)).fixedSize()
            Button { adding = .term; first = "" } label: { Label("Term", systemImage: "plus") }
                .buttonStyle(.rich(.zinc, size: .small)).fixedSize()
        }
        if let kind = adding { editor(kind) }
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(Glass.faint)
            TextField("Search…", text: $search).textFieldStyle(.plain)
        }
        .padding(.horizontal, 12).frame(height: 32).glassCard(radius: 10)

        GlassSection(title: "Engine support", footer: "Terms reach engines that take a vocabulary. Corrections always run after transcription.") {
            ForEach(Array(engines.enumerated()), id: \.element) { i, e in
                if i > 0 { RowDivider() }
                GlassRow(title: e.title + (e == voice.hearing ? "  · in use" : ""), detail: nil) {
                    StatusChip(text: e.supportsTerms ? "Terms + Corrections" : "Corrections",
                               color: e.supportsTerms ? Glass.accent : Glass.muted)
                }
            }
        }

        if !store.suggestions.isEmpty {
            GlassSection(title: "Suggested from your edits", footer: "Words you re-spelled right after dictating. Add one and it's fixed every time.") {
                ForEach(Array(store.suggestions.enumerated()), id: \.element.id) { i, e in
                    if i > 0 { RowDivider() }
                    HStack(spacing: 10) {
                        Text(e.heard).foregroundStyle(Glass.muted).strikethrough(color: Glass.faint)
                        Image(systemName: "arrow.right").font(.system(size: 10)).foregroundStyle(Glass.faint)
                        Text(e.text).font(.system(size: 13, weight: .semibold)).foregroundStyle(Glass.text)
                        Spacer()
                        Button("Add") { store.accept(e.id) }.buttonStyle(.rich(.emerald, size: .small))
                        Button("Dismiss") { store.remove(e.id) }.buttonStyle(.rich(.zinc, size: .small))
                    }
                    .padding(.horizontal, 14).padding(.vertical, 9)
                }
            }
        }

        GlassSection(title: shown.isEmpty ? "Nothing here yet" : "\(shown.count) \(filter == .all ? "entries" : filter.rawValue.lowercased())",
                     footer: shown.isEmpty ? "Add names, brands and jargon Autm mishears. “Train Word…” listens to you say it." : nil) {
            ForEach(Array(shown.enumerated()), id: \.element.id) { i, e in
                if i > 0 { RowDivider() }
                EntryRow(entry: e, store: store)
            }
        }
        .sheet(isPresented: $training) { TrainWordSheet(store: store) { training = false } }
    }

    private var engines: [SpeechEngine] {
        [voice.hearing] + [.local, .appleDictation, .deepgram, .groq].filter { $0 != voice.hearing }
    }

    private var shown: [DictionaryStore.Entry] {
        store.entries.filter { e in
            e.suggested != true &&
            (filter == .all || (filter == .terms ? e.kind == .term : e.kind == .correction)) &&
            (search.isEmpty || e.text.localizedCaseInsensitiveContains(search) || e.heard.localizedCaseInsensitiveContains(search))
        }
    }

    @ViewBuilder private func editor(_ kind: DictionaryStore.Entry.Kind) -> some View {
        HStack(spacing: 8) {
            if kind == .correction {
                TextField("Autm hears… (cloud code)", text: $first).textFieldStyle(.roundedBorder)
                Image(systemName: "arrow.right").foregroundStyle(Glass.faint)
                TextField("Write… (Claude Code)", text: $second).textFieldStyle(.roundedBorder)
            } else {
                TextField("A name, brand or word (Autm, Clef, Kubernetes)", text: $first).textFieldStyle(.roundedBorder)
            }
            Button("Add") {
                kind == .term ? store.addTerm(first) : store.addCorrection(heard: first, write: second)
                adding = nil
            }
            .buttonStyle(.rich(.emerald, size: .small))
            .disabled(first.isEmpty || (kind == .correction && second.isEmpty))
            Button("Cancel") { adding = nil }.buttonStyle(.rich(.zinc, size: .small))
        }
        .padding(10).glassCard(radius: 12)
    }
}

private struct EntryRow: View {
    let entry: DictionaryStore.Entry
    let store: DictionaryStore
    @State private var hovering = false

    var body: some View {
        HStack(spacing: 10) {
            StatusChip(text: entry.kind == .term ? "Term" : "Correction", color: entry.kind == .term ? Glass.accent : .orange)
            if entry.kind == .correction {
                Text(entry.heard).foregroundStyle(Glass.muted).strikethrough(color: Glass.faint)
                Image(systemName: "arrow.right").font(.system(size: 10)).foregroundStyle(Glass.faint)
            }
            Text(entry.text).font(.system(size: 13, weight: .semibold)).foregroundStyle(Glass.text)
            if entry.kind == .term {
                Button {
                    var e = entry; e.matchCase.toggle(); store.update(e)
                } label: {
                    Text("Aa").font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(entry.matchCase ? Glass.accent : Glass.faint)
                        .padding(.horizontal, 6).frame(height: 20)
                        .background(RoundedRectangle(cornerRadius: 5).fill(.white.opacity(entry.matchCase ? 0.1 : 0.04)))
                }
                .buttonStyle(.plain)
                .help(entry.matchCase ? "Always written exactly like this" : "Any capitalization")
            }
            Spacer()
            if hovering {
                Button { store.remove(entry.id) } label: { Image(systemName: "trash").foregroundStyle(Glass.faint) }
                    .buttonStyle(.plain).help("Remove")
            }
            Toggle("", isOn: Binding(get: { entry.enabled }, set: { var e = entry; e.enabled = $0; store.update(e) }))
                .toggleStyle(GlassToggleStyle())
        }
        .padding(.horizontal, 14).padding(.vertical, 9)
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
    }
}

/// Say the word three times; whatever the recognizer writes instead becomes a correction to it.
private struct TrainWordSheet: View {
    let store: DictionaryStore
    let done: () -> Void
    @State private var word = ""
    @State private var heard: [String] = []
    @State private var listening = false
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Train a word").font(.system(size: 17, weight: .bold))
            Text("Type the word, then say it three times. Whatever Autm hears instead is corrected to it from now on.")
                .font(.system(size: 12)).foregroundStyle(.secondary)
            TextField("The word, as it should be written", text: $word).textFieldStyle(.roundedBorder)
            HStack {
                Button(listening ? "Listening…" : heard.count >= 3 ? "Say it again" : "Say it (\(heard.count + 1) of 3)") { listen() }
                    .disabled(word.isEmpty || listening)
                Spacer()
                Text(heard.isEmpty ? "" : "Heard: " + heard.joined(separator: " · "))
                    .font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(2)
            }
            if let error { Text(error).font(.system(size: 11)).foregroundStyle(.orange) }
            HStack {
                Spacer()
                Button("Cancel", action: done)
                Button("Save") {
                    store.addTerm(word)
                    for h in Set(heard) where h.lowercased() != word.lowercased() { store.addCorrection(heard: h, write: word) }
                    done()
                }
                .keyboardShortcut(.defaultAction)
                .disabled(word.isEmpty || heard.isEmpty)
            }
        }
        .padding(20)
        .frame(width: 440)
    }

    private func listen() {
        listening = true
        error = nil
        Task { @MainActor in
            defer { listening = false }
            guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
                error = "Allow the microphone for Autm first"
                return
            }
            let capture = AudioCapture()
            let transcriber = makeTranscriber()
            do {
                try await transcriber.start { _ in }
                try capture.start(sink: { transcriber.append($0) }, level: { _ in })
                try await Task.sleep(for: .seconds(2.5))
                capture.stop()
                let text = await transcriber.finish().trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
                if text.isEmpty { error = "I didn't hear anything. Try again a little louder" } else { heard.append(text) }
            } catch {
                capture.stop()
                transcriber.cancel()
                self.error = "Couldn't listen: \(error.localizedDescription)"
            }
        }
    }
}

// MARK: Snippets

struct SnippetsPage: View {
    @Bindable private var store = SnippetStore.shared
    @State private var editing: SnippetStore.Snippet?
    @State private var trigger = ""
    @State private var text = ""
    @State private var adding = false
    @State private var note: String?

    var body: some View {
        HStack(spacing: 8) {
            if let note { Text(note).font(.system(size: 12)).foregroundStyle(Glass.muted) }
            Spacer()
            Menu("Import from Another App…") {
                Button("macOS Text Replacements") {
                    let n = store.importTextReplacements()
                    note = n == 0 ? "No text replacements found" : "Imported \(n)"
                }
                Button("A file (JSON or CSV)…") { importFile() }
            }
            .menuStyle(.borderlessButton).fixedSize()
            .padding(.horizontal, 10).frame(height: 28).glassCard(radius: 8)
            Button { startAdding() } label: { Label("Add Snippet", systemImage: "plus") }
                .buttonStyle(.rich(.zinc, size: .small))
        }
        if adding { editor }
        if store.snippets.isEmpty && !adding {
            VStack(spacing: 10) {
                Image(systemName: "text.badge.plus").font(.system(size: 34)).foregroundStyle(Glass.faint)
                Text("No snippets yet").font(.system(size: 15, weight: .semibold)).foregroundStyle(Glass.text)
                Text("Say “insert my address” and Autm types it. Triggers also expand in anything Autm types for you.")
                    .font(.system(size: 12)).foregroundStyle(Glass.muted).multilineTextAlignment(.center).frame(maxWidth: 360)
                Button("Add Snippet") { startAdding() }.buttonStyle(.rich(.emerald, size: .small))
            }
            .frame(maxWidth: .infinity).padding(.vertical, 60)
        } else if !store.snippets.isEmpty {
            GlassSection(title: "\(store.snippets.count) snippets", footer: "Say “insert / paste / type” and the trigger.") {
                ForEach(Array(store.snippets.enumerated()), id: \.element.id) { i, s in
                    if i > 0 { RowDivider() }
                    HStack(spacing: 10) {
                        Text(s.trigger).font(.system(size: 13, weight: .semibold, design: .monospaced)).foregroundStyle(Glass.accent)
                        Image(systemName: "arrow.right").font(.system(size: 10)).foregroundStyle(Glass.faint)
                        Text(s.text.replacingOccurrences(of: "\n", with: " ⏎ ")).font(.system(size: 12.5)).foregroundStyle(Glass.text).lineLimit(1)
                        Spacer()
                        Button { editing = s; trigger = s.trigger; text = s.text; adding = true } label: {
                            Image(systemName: "pencil").foregroundStyle(Glass.faint)
                        }.buttonStyle(.plain)
                        Button { store.remove(s.id) } label: { Image(systemName: "trash").foregroundStyle(Glass.faint) }.buttonStyle(.plain)
                        Toggle("", isOn: Binding(get: { s.enabled }, set: { var x = s; x.enabled = $0; store.update(x) }))
                            .toggleStyle(GlassToggleStyle())
                    }
                    .padding(.horizontal, 14).padding(.vertical, 9)
                }
            }
        }
    }

    private var editor: some View {
        VStack(alignment: .leading, spacing: 8) {
            TextField("Trigger (my address, sig, :email)", text: $trigger).textFieldStyle(.roundedBorder)
            TextEditor(text: $text).font(.system(size: 13)).frame(height: 90).scrollContentBackground(.hidden)
                .padding(6).glassCard(radius: 8)
            HStack {
                Spacer()
                Button("Cancel") { adding = false; editing = nil }.buttonStyle(.rich(.zinc, size: .small))
                Button("Save") {
                    if let e = editing { var x = e; x.trigger = trigger; x.text = text; store.update(x) }
                    else { store.add(trigger: trigger, text: text) }
                    adding = false; editing = nil
                }
                .buttonStyle(.rich(.emerald, size: .small))
                .disabled(trigger.trimmingCharacters(in: .whitespaces).isEmpty || text.isEmpty)
            }
        }
        .padding(10).glassCard(radius: 12)
    }

    private func startAdding() { editing = nil; trigger = ""; text = ""; adding = true }

    private func importFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json, .commaSeparatedText, .plainText]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        let n = store.importFile(url)
        note = n == 0 ? "Nothing to import in that file" : "Imported \(n)"
    }
}


/// A glass segmented control (the native one doesn't match Settings).
struct GlassSegments<T: Hashable>: View {
    let options: [T]
    let title: (T) -> String
    @Binding var selection: T
    @Namespace private var ns

    init(options: [T], title: KeyPath<T, String>, selection: Binding<T>) {
        self.options = options
        self.title = { $0[keyPath: title] }
        _selection = selection
    }

    var body: some View {
        HStack(spacing: 2) {
            ForEach(options, id: \.self) { o in
                Button { selection = o } label: {
                    Text(title(o))
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(selection == o ? Glass.text : Glass.muted)
                        .padding(.horizontal, 12).frame(height: 26)
                        .background {
                            if selection == o {
                                RoundedRectangle(cornerRadius: 7, style: .continuous).fill(.white.opacity(0.14))
                                    .matchedGeometryEffect(id: "seg", in: ns)
                            }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(3)
        .glassCard(radius: 10)
        .fixedSize()
        .animation(.spring(response: 0.3, dampingFraction: 0.8), value: selection)
    }
}
