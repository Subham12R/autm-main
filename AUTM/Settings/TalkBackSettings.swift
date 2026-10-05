import AVFoundation
import SwiftUI

/// Settings › Voice: when Autm talks back, and how it sounds.
struct TalkBackSections: View {
    @Bindable var voice: VoiceSettings
    let model: SettingsModel
    @State private var preview: Speaker?

    var body: some View {
        GlassSection(title: "Talking back", footer: voice.talkBack.detail) {
            GlassRow(title: "Autm speaks", symbol: "speaker.wave.2.fill") {
                Picker("", selection: $voice.talkBack) {
                    ForEach(VoiceSettings.TalkBack.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(width: 250)
            }
        }
        VoiceEngineSection(model: model) { say("Hi, I'm Autm. This is how I sound.", style: nil) }
        GlassSection(title: "Apple voice", footer: "Voices come from System Settings › Accessibility › Spoken Content; download a Premium one there for the most natural sound.") {
            HStack(spacing: 10) {
                ForEach(VoiceSettings.Style.allCases) { style in
                    StyleCard(style: style, selected: voice.style == style && voice.voiceID == nil) {
                        voice.style = style
                        voice.voiceID = nil
                        say("Hi, I'm Autm. This is how I sound.", style: style)
                    }
                }
            }
            .padding(12)
            RowDivider()
            GlassRow(title: "Voice", detail: "Or pick one yourself") {
                Picker("", selection: Binding(get: { voice.voiceID ?? "" },
                                              set: { voice.voiceID = $0.isEmpty ? nil : $0 })) {
                    Text("From the style").tag("")
                    Divider()
                    ForEach(Speaker.voices, id: \.identifier) { v in
                        Text(Self.label(v)).tag(v.identifier)
                    }
                }
                .labelsHidden()
                .frame(width: 220)
            }
            RowDivider()
            GlassRow(title: "Speed") {
                HStack(spacing: 10) {
                    Image(systemName: "tortoise.fill").foregroundStyle(Glass.faint)
                    Slider(value: $voice.speed, in: 0.8...1.3, step: 0.05).frame(width: 150)
                    Image(systemName: "hare.fill").foregroundStyle(Glass.faint)
                }
            }
            RowDivider()
            GlassRow(title: "Preview") {
                Button("Play") { say("Your timer is set for twenty minutes. Anything else?", style: nil) }
                    .buttonStyle(.rich(.zinc, size: .small))
            }
        }
    }

    private func say(_ text: String, style: VoiceSettings.Style?) {
        let s = preview ?? Speaker(settings: voice)
        preview = s
        s.say(text, style: style)
    }

    static func label(_ v: AVSpeechSynthesisVoice) -> String {
        let q = v.quality == .premium ? " · Premium" : v.quality == .enhanced ? " · Enhanced" : ""
        let region = Locale.current.localizedString(forIdentifier: v.language) ?? v.language
        return "\(v.name)\(q) (\(region))"
    }
}

private struct StyleCard: View {
    let style: VoiceSettings.Style
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 6) {
                Image(systemName: style.symbol)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(selected ? Glass.accent : Glass.muted)
                Text(style.title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Glass.text)
                Text(style.detail)
                    .font(.system(size: 11))
                    .foregroundStyle(Glass.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, minHeight: 86, alignment: .topLeading)
            .padding(10)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(.white.opacity(selected ? 0.1 : hovering ? 0.06 : 0.03))
                    .strokeBorder(selected ? Glass.accent.opacity(0.7) : .white.opacity(0.08), lineWidth: 1)
            )
            .contentShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help("Use the \(style.title) voice (plays a sample)")
    }
}
