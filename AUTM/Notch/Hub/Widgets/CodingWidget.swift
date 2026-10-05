import SwiftUI

/// AI Coding: every Claude Code and Codex session on this Mac (terminal, IDE or desktop app),
/// working ones first, with what each is doing right now.
struct CodingWidget: View {
    let store: CodingStore

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Circle().fill(store.active.isEmpty ? Glass.faint : Glass.accent).frame(width: 7, height: 7)
                    .shadow(color: store.active.isEmpty ? .clear : Glass.accent.opacity(0.8), radius: 4)
                Text(store.active.isEmpty ? "Nothing running" : "\(store.active.count) active")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(store.active.isEmpty ? Glass.muted : Glass.accent)
                Spacer()
                HubIconButton(symbol: "arrow.clockwise", size: 10.5) { Task { await store.refresh() } }
                    .help("Refresh")
            }
            if store.sessions.isEmpty {
                HubEmpty(symbol: "apple.terminal", text: "No Claude Code or Codex sessions today")
            } else {
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(store.active) { SessionRow(s: $0) }
                        if !store.recent.isEmpty {
                            Text("Recent")
                                .font(.system(size: 10.5, weight: .bold))
                                .foregroundStyle(Glass.faint)
                                .padding(.top, store.active.isEmpty ? 0 : 6)
                                .padding(.bottom, 2)
                            ForEach(store.recent.prefix(6)) { SessionRow(s: $0) }
                        }
                    }
                }
            }
        }
        .onAppear { store.watch() }
        .onDisappear { store.unwatch() }
    }
}

private struct SessionRow: View {
    let s: CodingSession

    var body: some View {
        HStack(alignment: .top, spacing: 11) {
            ZStack(alignment: .bottomTrailing) {
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(.white.opacity(0.07))
                    .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(.white.opacity(0.08), lineWidth: 1))
                    .frame(width: 30, height: 30)
                    .overlay(BrandMark(id: s.agent).frame(width: 14, height: 14))
                Circle().fill(dot).frame(width: 8, height: 8)
                    .overlay(Circle().strokeBorder(.black, lineWidth: 1.5))
                    .offset(x: 2, y: 2)
            }
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(s.project)
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(Glass.text)
                        .lineLimit(1)
                    chip(s.status.rawValue, color: dot, show: s.status != .idle)
                    if let m = s.model { chip(m, color: Glass.muted) }
                    chip(s.surface, color: Glass.faint)
                    if let b = s.branch {
                        HStack(spacing: 3) {
                            Image(systemName: "arrow.triangle.branch").font(.system(size: 9, weight: .semibold))
                            Text(b).font(.system(size: 10.5, weight: .medium, design: .monospaced)).lineLimit(1)
                        }
                        .foregroundStyle(Glass.faint)
                    }
                }
                Text(s.title.prefix(1).uppercased() + s.title.dropFirst())
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Glass.text.opacity(0.85))
                    .lineLimit(1)
                if let a = s.activity {
                    Text(a)
                        .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(Glass.muted)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 2) {
                TimelineView(.periodic(from: .now, by: 1)) { ctx in
                    Text(Self.age(s.status == .idle ? s.updated : s.started, at: ctx.date) + (s.status == .idle ? " ago" : ""))
                        .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                        .foregroundStyle(Glass.muted)
                }
                Text("\(s.messages) msgs" + (s.tokens > 0 ? " · \(UsageStore.tokens(s.tokens)) tok" : ""))
                    .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                    .foregroundStyle(Glass.faint)
            }
        }
        .padding(.vertical, 6)
        .opacity(s.status == .idle ? 0.75 : 1)
        .help(s.path)
    }

    private var dot: Color {
        switch s.status {
        case .running: Glass.accent
        case .waiting: Glass.amber
        case .idle: Glass.faint
        }
    }

    @ViewBuilder private func chip(_ text: String, color: Color, show: Bool = true) -> some View {
        if show {
            Text(text)
                .font(.system(size: 9.5, weight: .bold))
                .foregroundStyle(color)
                .padding(.horizontal, 6)
                .frame(height: 16)
                .background(Capsule().fill(color.opacity(0.14)))
        }
    }

    /// "4 min", "1 hr 35 min", "45 sec"
    static func age(_ since: Date, at now: Date) -> String {
        let s = Int(max(0, now.timeIntervalSince(since)))
        if s < 60 { return "\(s) sec" }
        if s < 3600 { return "\(s / 60) min" }
        return "\(s / 3600) hr \(s % 3600 / 60) min"
    }
}
