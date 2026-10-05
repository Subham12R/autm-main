import SwiftUI

/// AI Coding: every Claude Code and Codex session on this Mac (terminal, IDE or desktop app),
/// working ones first, with what each is doing right now.
struct CodingWidget: View {
    let store: CodingStore
    var usage: UsageStore? = nil
    @State private var view: View_ = .progress

    enum View_: String, CaseIterable { case progress = "Progress", usage = "Usage", sessions = "Sessions" }

    /// The session to follow: the one working now, else the latest.
    private var focus: CodingSession? { store.active.first ?? store.sessions.max { $0.updated < $1.updated } }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                if view == .progress, let s = focus {
                    BrandMark(id: s.agent)
                        .frame(width: 16, height: 16)
                        .frame(width: 28, height: 28)
                        .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(UsageRingsCard.color(s.agent).opacity(0.16)))
                        .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .strokeBorder(UsageRingsCard.color(s.agent).opacity(0.35), lineWidth: 1))
                    Text(s.agent == "codex" ? "Codex" : "Claude").font(.system(size: 15, weight: .bold)).foregroundStyle(.white)
                    if s.status != .idle {
                        Circle().fill(UsageRingsCard.color(s.agent)).frame(width: 6, height: 6)
                    }
                    Text(s.title).font(.system(size: 13, weight: .semibold)).foregroundStyle(UsageRingsCard.color(s.agent))
                        .lineLimit(1)
                } else {
                    Label(view.rawValue, systemImage: view == .usage ? "gauge.with.needle" : "apple.terminal")
                        .font(.system(size: 13, weight: .semibold)).foregroundStyle(.white)
                }
                Spacer(minLength: 8)
                GlassSegments(options: View_.allCases, title: \.rawValue, selection: $view)
            }
            switch view {
            case .progress: progress
            case .usage:
                if let usage { UsageRingsCard(store: usage) } else { HubEmpty(symbol: "gauge", text: "No usage yet") }
            case .sessions: sessions
            }
        }
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: view)
        .onAppear { store.watch() }
        .onDisappear { store.unwatch() }
    }

    /// The last steps (done ✓, the current one ▶), and a card for what it's doing right now.
    @ViewBuilder private var progress: some View {
        if let s = focus {
            HStack(alignment: .top, spacing: 14) {
                VStack(alignment: .leading, spacing: 7) {
                    let steps = Array(s.steps.suffix(4))
                    if steps.isEmpty {
                        Text("No steps yet").font(.system(size: 13)).foregroundStyle(Glass.muted)
                    }
                    ForEach(Array(steps.enumerated()), id: \.offset) { i, step in
                        let current = i == steps.count - 1 && s.status == .running
                        HStack(spacing: 9) {
                            Image(systemName: current ? "play.fill" : "checkmark")
                                .font(.system(size: 11, weight: .bold))
                                .foregroundStyle(UsageRingsCard.color(s.agent))
                                .frame(width: 14)
                            Text(step).font(.system(size: 13.5, weight: .medium))
                                .foregroundStyle(current ? .white : .white.opacity(0.75)).lineLimit(1)
                        }
                    }
                    Spacer(minLength: 0)
                    Text("\(s.project)\(s.branch.map { " · \($0)" } ?? "") · \(s.model ?? s.surface)")
                        .font(.system(size: 11, weight: .medium)).foregroundStyle(Glass.faint).lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                VStack(spacing: 6) {
                    Image(systemName: Self.symbol(s.activity))
                        .font(.system(size: 20, weight: .semibold))
                        .foregroundStyle(UsageRingsCard.color(s.agent))
                    Text(s.activity ?? (s.status == .waiting ? "Waiting for you" : "Done"))
                        .font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
                        .lineLimit(2).multilineTextAlignment(.center)
                    Text(s.status == .running ? "Working" : s.status == .waiting ? "Your turn" : "Idle")
                        .font(.system(size: 11.5, weight: .semibold)).foregroundStyle(Glass.muted)
                }
                .padding(12)
                .frame(width: 210)
                .frame(maxHeight: .infinity)
                .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(.white.opacity(0.06)))
            }
        } else {
            HubEmpty(symbol: "apple.terminal", text: "No Claude Code or Codex sessions today")
        }
    }

    private static func symbol(_ activity: String?) -> String {
        guard let a = activity else { return "checkmark.circle" }
        if a.hasPrefix("Search") { return "magnifyingglass" }
        if a.hasPrefix("Edit") { return "pencil" }
        if a.hasPrefix("Read") { return "doc.text" }
        if a.hasPrefix("Running") { return "terminal" }
        if a.hasPrefix("Looking") { return "globe" }
        return "sparkles"
    }

    @ViewBuilder private var sessions: some View {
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
