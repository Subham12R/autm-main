import SwiftUI

/// AI Usage: Claude Code, Codex (and Copilot with cloud limits on): tokens, estimated spend,
/// plan limits and the last two weeks, one card each.
struct UsageWidget: View {
    let store: UsageStore
    let settings: HubSettings

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 14) {
                total("Today", store.todayCost)
                total("30 days", store.monthCost)
                Spacer()
                if store.loading { ProgressView().controlSize(.mini) }
                HubIconButton(symbol: "arrow.clockwise", size: 10.5) { Task { await store.refresh() } }
                    .help("Refresh")
            }
            if store.providers.isEmpty {
                HubEmpty(symbol: "chart.bar",
                         text: store.loading ? "Reading usage on this Mac…" : "No Claude Code or Codex usage found on this Mac")
            } else {
                HStack(spacing: 8) {
                    ForEach(store.providers) { p in ProviderCard(p: p) }
                }
            }
        }
    }

    private func total(_ label: String, _ cost: Double) -> some View {
        HStack(spacing: 5) {
            Text(label).font(.system(size: 12, weight: .medium)).foregroundStyle(Glass.muted)
            Text(cost > 0 ? String(format: "$%.2f", cost) : "–")
                .font(.system(size: 13, weight: .bold).monospacedDigit())
                .foregroundStyle(Glass.text)
        }
        .help("Estimated from list API prices; plans aren't billed per token")
    }
}

private struct ProviderCard: View {
    let p: ProviderUsage

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                BrandMark(id: p.id).frame(width: 15, height: 15)
                Text(p.name).font(.system(size: 13, weight: .semibold)).foregroundStyle(Glass.text)
                if let plan = p.plan {
                    Text(plan)
                        .font(.system(size: 9.5, weight: .bold))
                        .foregroundStyle(Glass.text.opacity(0.8))
                        .padding(.horizontal, 6)
                        .frame(height: 16)
                        .background(Capsule().fill(.white.opacity(0.1)))
                }
                Spacer(minLength: 0)
            }
            // the count on its own line (it never wraps), "tokens today" under it, cost on the right
            HStack(alignment: .top, spacing: 4) {
                VStack(alignment: .leading, spacing: 0) {
                    Text(UsageStore.tokens(p.todayTokens))
                        .font(.system(size: 18, weight: .semibold).monospacedDigit())
                        .foregroundStyle(Glass.text)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                    Text("tokens today").font(.system(size: 10, weight: .medium)).foregroundStyle(Glass.faint)
                        .lineLimit(1)
                }
                Spacer(minLength: 4)
                if let c = p.todayCost, c > 0.005 {
                    Text(String(format: "$%.2f", c))
                        .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                        .foregroundStyle(Glass.muted)
                        .padding(.top, 3)
                }
            }
            if p.limits.isEmpty {
                Trend(values: p.daily)
            } else {
                ForEach(p.limits.prefix(2)) { l in LimitBar(limit: l) }
            }
            Spacer(minLength: 0)
        }
        .padding(10)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .glassCard(radius: 14)
        .help(p.note ?? "")
    }
}

private struct LimitBar: View {
    let limit: UsageLimit

    var body: some View {
        let stale = limit.resets.map { $0 < .now } ?? false        // that window has reset since
        let used = stale ? 0 : limit.used
        let tint = used >= 0.85 ? Glass.rose : used >= 0.6 ? Glass.amber : .white.opacity(0.85)
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 4) {
                Text(limit.name).font(.system(size: 10.5, weight: .semibold)).foregroundStyle(Glass.text.opacity(0.85))
                    .lineLimit(1)
                    .fixedSize()
                Text(detail(stale: stale))
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundStyle(Glass.faint)
                    .lineLimit(1)
                Spacer(minLength: 2)
                Text("\(Int(used * 100))%")
                    .font(.system(size: 10.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Glass.text.opacity(0.85))
            }
            HubBar(value: used, tint: tint)
                .opacity(stale ? 0.4 : 1)
        }
    }
}

extension LimitBar {
    /// "resets in 2 hr", or for an old reading: "reset since Aug 25"
    func detail(stale: Bool) -> String {
        guard let r = limit.resets else { return "" }
        if stale {
            return "· reset"
        }
        return "· " + r.formatted(.relative(presentation: .numeric, unitsStyle: .abbreviated))
    }
}

/// The service's own logo (AUTM/Resources/Logos). Claude keeps its orange; the black marks
/// (OpenAI, Copilot) are drawn white.
struct BrandMark: View {
    let id: String

    private static let cache: [String: NSImage] = {
        var out: [String: NSImage] = [:]
        for (key, file) in [("claude", "claude"), ("codex", "openai"), ("copilot", "copilot")] {
            guard let url = Bundle.main.url(forResource: file, withExtension: "svg"),
                  let img = NSImage(contentsOf: url) else { continue }
            img.isTemplate = key != "claude"
            out[key] = img
        }
        return out
    }()

    /// Tools without a logo file use their app's own icon (Cursor, Antigravity).
    private static func appIcon(_ id: String) -> NSImage? {
        let names = ["cursor": "Cursor", "antigravity": "Antigravity"]
        guard let name = names[id] else { return nil }
        let path = "/Applications/\(name).app"
        guard FileManager.default.fileExists(atPath: path) else { return nil }
        return NSWorkspace.shared.icon(forFile: path)
    }

    var body: some View {
        if let img = Self.cache[id] {
            Image(nsImage: img).resizable().scaledToFit().foregroundStyle(.white)
        } else if let icon = Self.appIcon(id) {
            Image(nsImage: icon).resizable().scaledToFit()
        } else {
            Image(systemName: "sparkles").resizable().scaledToFit().foregroundStyle(Glass.muted)
        }
    }
}

/// Tokens per day, last two weeks.
private struct Trend: View {
    let values: [Int]

    var body: some View {
        GeometryReader { g in
            let top = max(values.max() ?? 1, 1)
            HStack(alignment: .bottom, spacing: 2) {
                ForEach(Array(values.enumerated()), id: \.offset) { i, v in
                    RoundedRectangle(cornerRadius: 1.5)
                        .fill(i == values.count - 1 ? Glass.accent : .white.opacity(0.3))
                        .frame(height: max(2, g.size.height * CGFloat(v) / CGFloat(top)))
                }
            }
            .frame(maxHeight: .infinity, alignment: .bottom)
        }
        .frame(maxHeight: 44)
        .help("Tokens per day, last 14 days")
    }
}
