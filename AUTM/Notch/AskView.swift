import SwiftUI

/// Expanded-notch variant for a question from the agent: say the answer, or tap a suggestion.
struct AskView: View {
    let request: AskRequest
    let listening: Bool
    let level: Double

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .center, spacing: 14) {
                GlassTile(size: 44) {
                    if listening {
                        LevelMeter(level: level, height: 18, barWidth: 3)
                    } else {
                        Image(systemName: "questionmark.bubble.fill")
                            .font(.system(size: 18, weight: .semibold))
                            .foregroundStyle(Theme.textPrimary)
                    }
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text(request.question)
                        .font(.system(.title3, weight: .semibold))
                        .tracking(-0.35)
                        .foregroundStyle(Theme.textPrimary)
                        .lineLimit(2)
                    Text(listening ? "Listening for your answer…" : "Answer below, or hold ⌥Space and say it")
                        .font(.system(.subheadline))
                        .foregroundStyle(Theme.textMuted)
                }
                Spacer(minLength: 0)
            }
            HStack(spacing: 8) {
                ForEach(request.suggestions.prefix(3), id: \.self) { s in
                    Button(s) { request.resolve(s, .text) }
                        .buttonStyle(.rich(.zinc, size: .small))
                }
                Spacer()
                Button("Cancel") { request.resolve("", .text) }
                    .buttonStyle(.rich(.zinc, size: .small))
            }
        }
    }
}
