import SwiftUI

/// Screen Time: today's total against yesterday, the day hour by hour, and the apps it went to.
struct ScreenTimeWidget: View {
    let store: ScreenTimeStore

    private static let tint = Color(red: 0.55, green: 0.45, blue: 1.0)

    var body: some View {
        TimelineView(.periodic(from: .now, by: 15)) { _ in
            HStack(alignment: .top, spacing: 16) {
                VStack(alignment: .leading, spacing: 4) {
                    HubLabel(text: "Today", symbol: "hourglass")
                    Text(ScreenTimeStore.duration(store.today.total))
                        .font(.system(size: 30, weight: .semibold).monospacedDigit())
                        .tracking(-1)
                        .foregroundStyle(Glass.text)
                    Text(comparison)
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(Glass.muted)
                    Spacer(minLength: 6)
                    HourBars(hours: store.today.hours, tint: Self.tint)
                    HStack {
                        ForEach(["12 AM", "6", "12 PM", "6"], id: \.self) { t in
                            Text(t).frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                    .font(.system(size: 9, weight: .medium))
                    .foregroundStyle(Glass.faint)
                }
                .frame(width: 250)
                .padding(12)
                .glassCard(radius: 14)

                VStack(alignment: .leading, spacing: 7) {
                    HubLabel(text: "Most used", symbol: "square.stack.3d.up")
                    let top = store.top(4)
                    if top.isEmpty {
                        Text("Counting from now. Nothing leaves this Mac.")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(Glass.faint)
                    }
                    let most = max(top.first?.seconds ?? 1, 1)
                    ForEach(top) { app in
                        HStack(spacing: 9) {
                            if let icon = ScreenTimeStore.icon(of: app.bundleID) {
                                Image(nsImage: icon).resizable().frame(width: 20, height: 20)
                            }
                            VStack(alignment: .leading, spacing: 3) {
                                HStack {
                                    Text(app.name)
                                        .font(.system(size: 12, weight: .semibold))
                                        .foregroundStyle(Glass.text)
                                        .lineLimit(1)
                                    Spacer()
                                    Text(ScreenTimeStore.duration(app.seconds))
                                        .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                                        .foregroundStyle(Glass.muted)
                                }
                                HubBar(value: app.seconds / most, tint: Self.tint)
                            }
                        }
                    }
                    Spacer(minLength: 0)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
    }

    private var comparison: String {
        let t = store.today.total, y = store.yesterday.total
        guard y >= 60 else { return "Counting on this Mac" }
        let diff = t - y
        if abs(diff) < 300 { return "About the same as yesterday" }
        return diff > 0 ? "\(ScreenTimeStore.duration(diff)) more than yesterday so far"
            : "\(ScreenTimeStore.duration(-diff)) less than all of yesterday"
    }
}

/// 24 bars, one per hour (minutes used), the current hour brightest.
private struct HourBars: View {
    let hours: [Double]
    let tint: Color

    var body: some View {
        let now = Calendar.current.component(.hour, from: .now)
        GeometryReader { g in
            HStack(alignment: .bottom, spacing: 2) {
                ForEach(0..<24, id: \.self) { h in
                    let v = h < hours.count ? hours[h] : 0
                    RoundedRectangle(cornerRadius: 1.5)
                        .fill(h == now ? tint : tint.opacity(v > 0 ? 0.55 : 0.12))
                        .frame(height: max(2, g.size.height * CGFloat(min(v / 3600, 1))))
                }
            }
            .frame(maxHeight: .infinity, alignment: .bottom)
        }
        .frame(height: 44)
    }
}
