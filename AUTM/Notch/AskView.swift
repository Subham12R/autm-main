import SwiftUI

/// Expanded-notch variant for a question from the agent: say the answer, or tap a suggestion.
struct AskView: View {
    static let maxSuggestions = 6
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
                        .fixedSize(horizontal: false, vertical: true)
                    Text(listening ? "Listening for your answer…" : "Answer below, or hold ⌥Space and say it")
                        .font(.system(.subheadline))
                        .foregroundStyle(Theme.textMuted)
                }
                Spacer(minLength: 0)
            }
            // every suggestion, whole, then Cancel: they wrap to more rows rather than being cut or dropped
            ChipFlow(spacing: 8) {
                ForEach(request.suggestions.prefix(AskView.maxSuggestions), id: \.self) { s in
                    Button(s) { request.resolve(s, .text) }
                        .buttonStyle(.rich(.zinc, size: .small))
                        .lineLimit(1)
                }
                Button("Cancel") { request.resolve("", .text) }
                    .buttonStyle(.rich(.zinc, size: .small))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// Chips left to right, wrapping to the next row when the next one doesn't fit.
struct ChipFlow: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = arrange(width: proposal.width ?? .infinity, subviews)
        let height = rows.map(\.height).reduce(0, +) + spacing * CGFloat(max(0, rows.count - 1))
        let width = rows.map(\.width).max() ?? 0
        return CGSize(width: proposal.width.map { min($0, width) } ?? width, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var y = bounds.minY
        for row in arrange(width: bounds.width, subviews) {
            var x = bounds.minX
            for i in row.items {
                let s = subviews[i].sizeThatFits(.unspecified)
                subviews[i].place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(width: min(s.width, bounds.width), height: s.height))
                x += min(s.width, bounds.width) + spacing
            }
            y += row.height + spacing
        }
    }

    private struct Row { var items: [Int] = []; var width: CGFloat = 0; var height: CGFloat = 0 }

    private func arrange(width: CGFloat, _ subviews: Subviews) -> [Row] {
        var rows = [Row()]
        for i in subviews.indices {
            let s = subviews[i].sizeThatFits(.unspecified)
            let w = min(s.width, width)
            if !rows[rows.count - 1].items.isEmpty, rows[rows.count - 1].width + spacing + w > width { rows.append(Row()) }
            var r = rows[rows.count - 1]
            r.width += (r.items.isEmpty ? 0 : spacing) + w
            r.height = max(r.height, s.height)
            r.items.append(i)
            rows[rows.count - 1] = r
        }
        return rows
    }

    /// Rows the chips need in `width` (estimated from their text), for sizing the notch before layout.
    static func rows(_ labels: [String], width: CGFloat, spacing: CGFloat = 8) -> Int {
        var rows = 1, x: CGFloat = 0
        for l in labels {
            let w = min(CGFloat(l.count) * 7.4 + 26, width)
            if x > 0, x + spacing + w > width { rows += 1; x = 0 }
            x += (x > 0 ? spacing : 0) + w
        }
        return rows
    }
}
