import SwiftUI

/// Expanded-notch variant: what's about to happen, and Approve / Deny.
struct ConfirmView: View {
    let request: ConfirmRequest
    var listening = false
    var level: Double = 0
    let onAnswer: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .center, spacing: 14) {
                GlassTile(size: 44) {
                    Image(systemName: symbol)
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(tint)
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text(request.prompt)
                        .font(.system(.title3, weight: .semibold))
                        .tracking(-0.35)
                        .foregroundStyle(Theme.textPrimary)
                        .lineLimit(2)                       // the warning ("This can't be undone") must show
                        .minimumScaleFactor(0.85)
                        .fixedSize(horizontal: false, vertical: true)
                    if let detail = request.detail, request.preview == nil {
                        Text(detail)
                            .font(request.risk == .terminal ? .system(.subheadline, design: .monospaced) : .system(.subheadline))
                            .foregroundStyle(Theme.textMuted)
                            .lineLimit(2)
                            .truncationMode(.middle)
                            .textSelection(.enabled)
                    }
                }
                Spacer(minLength: 0)
            }
            if let preview = request.preview {
                Text(preview)
                    .font(.system(.subheadline))
                    .foregroundStyle(Theme.textPrimary.opacity(0.88))
                    .lineLimit(ConfirmRequest.maxPreviewLines)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12).padding(.vertical, 9)
                    .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(.white.opacity(0.06)))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(.white.opacity(0.08), lineWidth: 1))
            }
            HStack(spacing: 10) {
                if listening {
                    LevelMeter(level: level, height: 12, barWidth: 2)
                    Text("Say \u{201C}approve\u{201D} or \u{201C}deny\u{201D}")
                        .font(.system(.caption, weight: .medium))
                        .foregroundStyle(Theme.textPrimary.opacity(0.85))
                } else {
                    Text("⌥Esc to stop")
                        .font(.system(.caption))
                        .foregroundStyle(Theme.textMuted.opacity(0.7))
                }
                Spacer()
                Button("Deny") { onAnswer(false) }
                    .buttonStyle(.rich(.zinc))
                Button("Approve") { onAnswer(true) }
                    .buttonStyle(.rich(request.risk == .destructive ? .light : .emerald))
            }
        }
    }

    private var symbol: String {
        switch request.risk {
        case .terminal: "terminal.fill"
        case .destructive: "exclamationmark.triangle.fill"
        case .write: "square.and.pencil"
        }
    }

    private var tint: Color {
        request.risk == .destructive ? Color(red: 1.0, green: 0.72, blue: 0.3) : Theme.textPrimary
    }
}
