import AppKit
import SwiftUI

/// Settings › Dictation: its own shortcut, how it types, cleanup, the indicator, and history.
struct DictationPage: View {
    @Bindable var voice: VoiceSettings
    @Bindable private var s = DictationSettings.shared
    @Bindable private var hotkeys = HotkeySettings.shared
    private let history = DictationHistory.shared

    var body: some View {
        GlassSection(title: "Dictation", footer: "Separate from talking to Autm: what you say is typed where your cursor is, in any app, and never runs as a request. It uses your Hearing engine (Whisper small on this Mac by default), Dictionary and Snippets.") {
            GlassRow(title: "Dictation", detail: "On: the shortcut below works in every app", symbol: "mic.badge.plus") {
                Toggle("", isOn: $s.enabled).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Shortcut", detail: s.mode == .hold ? "Hold it while you talk" : "Press to start, press again to stop") {
                ShortcutRecorder(action: .dictate, settings: hotkeys)
            }
            RowDivider()
            LanguageRow(voice: voice)
            RowDivider()
            GlassRow(title: "Mode") {
                GlassSegments(options: DictationSettings.Mode.allCases, title: \.rawValue, selection: $s.mode)
            }
            RowDivider()
            GlassRow(title: "Insert by", detail: s.insert == .paste ? "Pastes, then puts your clipboard back" : "Types it out, key by key") {
                GlassSegments(options: DictationSettings.Insert.allCases, title: \.rawValue, selection: $s.insert)
            }
        }

        GlassSection(title: "Clean up", footer: "All on this Mac. Each app gets its own style: formal in Mail, casual in chats, exactly as said in terminals and code editors. If Qwen's version changes your words, the plain cleanup is kept instead.") {
            GlassRow(title: "Clean up", detail: "Fillers, your own fixes (“at 5, actually 6”), “comma” and “new line”, emails and links, lists", symbol: "scissors") {
                Toggle("", isOn: $s.removeFillers).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Polish with Qwen", detail: "Smoother sentences and paragraphs, same words", symbol: "sparkles") {
                Toggle("", isOn: $s.mindCleanup).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Edit selected text", detail: "Select text, then say “make this more formal” or “translate to Hindi”", symbol: "text.cursor") {
                Toggle("", isOn: $s.commands).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Learn from your edits", detail: "A word you re-spell after dictating is suggested for your Dictionary", symbol: "book.closed") {
                Toggle("", isOn: $s.learnEdits).toggleStyle(GlassToggleStyle())
            }
        }

        GlassSection(title: "Screen", footer: "Reads the text in the window you're in (Accessibility; a screenshot only if that has too little). Replies are drafted by your Writing model, which gets that text. Say “reply to this”, or “write back saying I'm free Friday”, and the draft is pasted into the reply box. Autm never presses Send.") {
            GlassRow(title: "Use what's on screen", detail: "Fixes names and terms you say; drafts replies", symbol: "rectangle.and.text.magnifyingglass") {
                Toggle("", isOn: $s.screenAware).toggleStyle(GlassToggleStyle())
            }
        }

        GlassSection(title: "Indicator", footer: "The preview shows while this page is open.") {
            preview
            RowDivider()
            option("Style", DictationSettings.Style.allCases, $s.style)
            RowDivider()
            option("Size", DictationSettings.Size.allCases, $s.size)
            RowDivider()
            option("Theme", DictationSettings.Theme.allCases, $s.theme)
            RowDivider()
            option("Visibility", DictationSettings.Visibility.allCases, $s.visibility)
            RowDivider()
            option("Display", DictationSettings.Display.allCases, $s.display)
            RowDivider()
            option("Position", DictationSettings.Position.allCases, $s.position)
            RowDivider()
            option("Right side", DictationSettings.RightSide.allCases, $s.rightSide)
        }

        GlassSection(title: "History", footer: "Kept on this Mac only, in dictation.jsonl.") {
            GlassRow(title: "Keep", symbol: "clock.arrow.circlepath") {
                GlassSegments(options: [0, 1, 7, 30, -1], title: \.keepTitle, selection: $s.historyDays)
            }
            if !history.entries.isEmpty {
                ForEach(history.entries.prefix(30)) { e in
                    RowDivider()
                    HistoryRow(entry: e, history: history)
                }
                RowDivider()
                GlassRow(title: "\(history.entries.count) dictations") {
                    Button("Clear all") { history.clear() }.buttonStyle(.rich(.rose, size: .small))
                }
            }
        }
        .onAppear { s.previewing = true }
        .onDisappear { s.previewing = false }
    }

    private var preview: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12)
                .fill(LinearGradient(colors: [Color(white: 0.32), Color(white: 0.18)], startPoint: .top, endPoint: .bottom))
            if s.style == .notch {
                VStack(spacing: 0) {
                    UnevenRoundedRectangle(bottomLeadingRadius: 12, bottomTrailingRadius: 12)
                        .fill(.black)
                        .frame(width: 200, height: 30)
                        .overlay(Text("Dictating…").font(.system(size: 11, weight: .medium)).foregroundStyle(.white.opacity(0.8)))
                    Spacer()
                }
            } else {
                DictationBadge(forceStyle: s.style)
            }
        }
        .frame(height: 100)
        .padding(12)
    }

    private func option<T: RawRepresentable & Hashable & CaseIterable>(_ title: String, _ options: T.AllCases,
                                                                       _ value: Binding<T>) -> some View
        where T.RawValue == String {
        GlassRow(title: title) {
            GlassSegments(options: Array(options), title: \.rawValue, selection: value)
        }
    }
}

private struct HistoryRow: View {
    let entry: DictationHistory.Entry
    let history: DictationHistory
    @State private var hovering = false

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(entry.text)
                    .font(.system(size: 12.5))
                    .foregroundStyle(Glass.text)
                    .lineLimit(3)
                    .textSelection(.enabled)
                Text([entry.app, entry.date.formatted(.relative(presentation: .named))].compactMap { $0 }.joined(separator: " · "))
                    .font(.system(size: 11))
                    .foregroundStyle(Glass.muted)
            }
            Spacer(minLength: 8)
            HStack(spacing: 4) {
                Button("Copy") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(entry.text, forType: .string)
                }
                Button("Insert") { try? Actions.paste(entry.text) }
                    .help("Paste it where your cursor is")
                Button {
                    history.delete(entry.id)
                } label: { Image(systemName: "trash") }
            }
            .buttonStyle(.rich(.zinc, size: .small))
            .opacity(hovering ? 1 : 0.55)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .onHover { hovering = $0 }
    }
}

private extension Int {
    var keepTitle: String {
        switch self {
        case 0: "Off"
        case 1: "1 day"
        case -1: "Forever"
        default: "\(self) days"
        }
    }
}
