import SwiftUI

extension ActivityTint {
    var color: Color {
        switch self {
        case .green: Color(red: 0.3, green: 0.85, blue: 0.45)
        case .amber: Glass.amber
        case .blue: Color(red: 0.3, green: 0.6, blue: 1.0)
        case .rose: Glass.rose
        case .white: .white
        case .violet: Color(red: 0.7, green: 0.55, blue: 1.0)
        }
    }
}

/// The closed notch grown into two lines for a moment: icon, title over detail, and an accessory
/// (eject, a value, show in Finder). Tapping it puts it away.
struct ActivityBannerView: View {
    let banner: ActivityBanner
    let center: ActivityCenter

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: banner.symbol)
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(banner.tint.color)
                .frame(width: 38, height: 38)
                .background(Circle().fill(banner.tint.color.opacity(0.16)))
            VStack(alignment: .leading, spacing: 1) {
                Text(banner.title)
                    .font(.system(size: 14, weight: .bold))
                    .tracking(-0.2)
                    .foregroundStyle(.white)
                    .lineLimit(1)
                Text(banner.subtitle)
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(Glass.muted)
                    .lineLimit(1)
            }
            Spacer(minLength: 8)
            accessory
        }
        .padding(.horizontal, 20)
        .contentShape(Rectangle())
        .onTapGesture { center.dismissBanner() }
    }

    @ViewBuilder private var accessory: some View {
        switch banner.accessory {
        case .none: EmptyView()
        case .value(let text, let tint):
            Text(text)
                .font(.system(size: 22, weight: .bold).monospacedDigit())
                .foregroundStyle(tint.color)
        case .eject(let url):
            CircleButton(symbol: "eject.fill", size: 32) { center.eject(url) }
                .help("Eject")
        case .reveal(let url):
            CircleButton(symbol: "magnifyingglass", size: 32) {
                NSWorkspace.shared.activateFileViewerSelecting([url])
                center.dismissBanner()
            }
            .help("Show in Finder")
        }
    }
}

/// A call in progress: a green phone and how long it's been.
struct CallWing: View {
    let since: Date

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            HStack(spacing: 3) {
                Image(systemName: "phone.fill").font(.system(size: 10, weight: .bold))
                Text(Self.elapsed(ctx.date.timeIntervalSince(since)))
                    .font(.system(size: 11, weight: .semibold).monospacedDigit())
            }
            .foregroundStyle(ActivityTint.green.color)
            .fixedSize()
        }
    }

    static func elapsed(_ s: TimeInterval) -> String {
        let t = Int(max(0, s))
        return t >= 3600 ? String(format: "%d:%02d:%02d", t / 3600, (t % 3600) / 60, t % 60)
            : String(format: "%d:%02d", t / 60, t % 60)
    }
}

/// A waveform of thin bars, brightest in the middle (a call's audio).
struct CallWaveform: View {
    var tint: Color = ActivityTint.green.color
    var bars = 9
    var paused = false

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 20, paused: paused)) { ctx in
            let t = ctx.date.timeIntervalSinceReferenceDate
            HStack(spacing: 1.5) {
                ForEach(0..<bars, id: \.self) { i in
                    let mid = 1 - abs(Double(i) - Double(bars - 1) / 2) / (Double(bars) / 2)
                    let h = 0.25 + 0.75 * mid * (0.5 + 0.5 * abs(sin(t * (4 + Double(i % 3)) + Double(i))))
                    Capsule().fill(tint.opacity(0.55 + 0.45 * mid)).frame(width: 2, height: 12 * h)
                }
            }
            .frame(height: 12)
        }
    }
}

/// A round activity beside the closed notch (keep-awake, a running timer).
struct Satellite<Content: View>: View {
    var tint: Color
    @ViewBuilder var content: Content

    var body: some View {
        content
            .frame(width: 30, height: 30)
            .background(Circle().fill(Color.black))
            .overlay(Circle().strokeBorder(tint.opacity(0.35), lineWidth: 1))
            .shadow(color: .black.opacity(0.35), radius: 6, y: 3)
    }
}

/// A timer's progress as a ring with its glyph.
struct TimerRing: View {
    let timer: NotchTimer

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            ZStack {
                Circle().stroke(Glass.amber.opacity(0.22), lineWidth: 2.5)
                Circle().trim(from: 0, to: 1 - timer.progress(at: ctx.date))
                    .stroke(Glass.amber, style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Image(systemName: timer.isPaused ? "pause.fill" : "timer")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(Glass.amber)
            }
            .padding(5)
        }
    }
}
