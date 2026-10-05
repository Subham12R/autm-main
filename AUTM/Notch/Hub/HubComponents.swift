import SwiftUI

// Small pieces shared by the hub widgets. Same dark-glass language as Settings (Theme/Glass.swift).

/// Muted section label: "Today", "Reminders"...
struct HubLabel: View {
    let text: String
    var symbol: String?

    var body: some View {
        HStack(spacing: 5) {
            if let symbol {
                Image(systemName: symbol).font(.system(size: 10.5, weight: .semibold))
            }
            Text(text).font(.system(size: 11.5, weight: .semibold)).tracking(-0.1)
        }
        .foregroundStyle(Glass.muted)
    }
}

/// Round icon button: faint until hovered, a soft glass disc behind it when `filled`.
struct HubIconButton: View {
    let symbol: String
    var size: CGFloat = 13
    var filled = false
    var tint: Color = Glass.text
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: size, weight: .semibold))
                .foregroundStyle(hovering || filled ? tint : tint.opacity(0.55))
                .frame(width: size * 2.1, height: size * 2.1)
                .background(Circle().fill(.white.opacity(filled ? 0.14 : hovering ? 0.08 : 0)))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.15), value: hovering)
    }
}

/// Thin capsule meter with a glass track.
struct HubBar: View {
    let value: Double            // 0...1
    var tint: Color = .white.opacity(0.85)

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(.white.opacity(0.08))
                Capsule()
                    .fill(LinearGradient(colors: [tint, tint.opacity(0.75)], startPoint: .top, endPoint: .bottom))
                    .frame(width: max(4, g.size.width * min(max(value, 0), 1)))
            }
        }
        .frame(height: 5)
        .animation(.easeOut(duration: 0.4), value: value)
    }
}

/// A tiny line chart (network traffic).
struct Sparkline: View {
    let values: [Double]
    var tint: Color = Glass.muted

    var body: some View {
        GeometryReader { g in
            let top = max(values.max() ?? 1, 1)
            Path { p in
                for (i, v) in values.enumerated() {
                    let x = g.size.width * CGFloat(i) / CGFloat(max(values.count - 1, 1))
                    let y = g.size.height * (1 - CGFloat(v / top))
                    i == 0 ? p.move(to: CGPoint(x: x, y: y)) : p.addLine(to: CGPoint(x: x, y: y))
                }
            }
            .stroke(tint, style: StrokeStyle(lineWidth: 1.2, lineCap: .round, lineJoin: .round))
        }
    }
}

/// Glass capsule text field with a leading symbol; Return submits.
struct HubField: View {
    let placeholder: String
    var symbol = "plus.circle.fill"
    @Binding var text: String
    let submit: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: symbol)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(text.isEmpty ? Glass.muted : Glass.accent)
            TextField(placeholder, text: $text)
                .textFieldStyle(.plain)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(Glass.text)
                .onSubmit(submit)
        }
        .padding(.horizontal, 12)
        .frame(height: 32)
        .glassCard(radius: 10)
    }
}

/// Empty / needs-permission state: symbol, one line, optional rich button.
struct HubEmpty: View {
    let symbol: String
    let text: String
    var button: String?
    var action: (() -> Void)?

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 22, weight: .medium))
                .foregroundStyle(Glass.faint)
            Text(text)
                .font(.system(size: 12.5, weight: .medium))
                .foregroundStyle(Glass.muted)
                .multilineTextAlignment(.center)
            if let button, let action {
                Button(button, action: action).buttonStyle(.rich(.zinc, size: .small))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// Round check button (reminders, to-dos).
struct CheckCircle: View {
    let done: Bool
    var color: Color = Glass.muted
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            ZStack {
                Circle().strokeBorder(done ? Glass.accent : color.opacity(hovering ? 1 : 0.8), lineWidth: 1.5)
                if done || hovering {
                    Image(systemName: "checkmark")
                        .font(.system(size: 8.5, weight: .heavy))
                        .foregroundStyle(done ? .white : color)
                }
            }
            .background(Circle().fill(done ? Glass.accent : .clear))
            .frame(width: 16, height: 16)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
    }
}
