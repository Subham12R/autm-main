import SwiftUI

/// Batteries, like the macOS widget: this Mac and every connected Bluetooth device that reports a
/// level (AirPods left / right / case, mice, keyboards, headphones), as rings.
struct BatteriesWidget: View {
    let store: SystemStore

    private struct Ring: Identifiable, Hashable {
        var id: String { label + symbol }
        let label: String
        let percent: Int
        let symbol: String
        var charging = false
    }

    private struct Group: Identifiable {
        let id: String
        let name: String
        let rings: [Ring]
    }

    /// This Mac, then each device with its parts (AirPods: Left, Right, Case). macOS can list one
    /// device under two entries, so the same part only shows once.
    private var groups: [Group] {
        var out: [Group] = []
        if let b = store.battery {
            out.append(Group(id: "mac", name: "This Mac",
                             rings: [Ring(label: "", percent: b.percent, symbol: "laptopcomputer", charging: b.charging)]))
        }
        var seen = Set<String>()
        for d in store.devices {
            let name = d.name.replacingOccurrences(of: #"^.*?[’']s\s+"#, with: "", options: .regularExpression)
            let rings = d.parts.compactMap { p -> Ring? in
                let label = ["L": "Left", "R": "Right"][p.label] ?? p.label
                guard seen.insert("\(name)|\(label)").inserted else { return nil }
                return Ring(label: label, percent: p.percent, symbol: p.symbol)
            }
            if !rings.isEmpty { out.append(Group(id: d.name, name: name, rings: rings)) }
        }
        return out
    }

    var body: some View {
        let all = groups
        VStack(spacing: 10) {
            if all.isEmpty {
                HubEmpty(symbol: "battery.0percent", text: "No batteries to show. Connect AirPods, a mouse or a keyboard")
            } else {
                HStack(alignment: .top, spacing: 34) {
                    ForEach(all) { g in
                        VStack(spacing: 8) {
                            HStack(alignment: .top, spacing: 14) {
                                ForEach(g.rings) { ring($0) }
                            }
                            Text(g.name)
                                .font(.system(size: 11.5, weight: .semibold))
                                .foregroundStyle(Glass.muted)
                                .lineLimit(1)
                        }
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                if store.devices.isEmpty {
                    Text("No Bluetooth devices with a battery are connected")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(Glass.faint)
                }
            }
        }
        .onAppear { store.watch() }
        .onDisappear { store.unwatch() }
        .task {
            while !Task.isCancelled {                      // AirPods drain and charge; keep it current
                store.refreshDevices()
                try? await Task.sleep(for: .seconds(10))
            }
        }
    }

    private func ring(_ r: Ring) -> some View {
        let low = r.percent <= 20 && !r.charging
        let tint = low ? Glass.rose : Color(red: 0.30, green: 0.85, blue: 0.40)
        return VStack(spacing: 7) {
            ZStack {
                Circle().stroke(.white.opacity(0.1), lineWidth: 6)
                Circle()
                    .trim(from: 0, to: Double(max(r.percent, 2)) / 100)
                    .stroke(tint, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                    .shadow(color: tint.opacity(0.4), radius: 4)
                Symbol(name: r.symbol, size: 20)
                if r.charging {
                    Image(systemName: "bolt.fill")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(tint)
                        .offset(y: -38)
                }
            }
            .frame(width: 66, height: 66)
            Text("\(r.percent)%")
                .font(.system(size: 14, weight: .semibold).monospacedDigit())
                .foregroundStyle(Glass.text)
            if !r.label.isEmpty {
                Text(r.label)
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(Glass.faint)
            }
        }
        .animation(.easeOut(duration: 0.4), value: r.percent)
    }
}

/// An SF Symbol drawn through AppKit as a white template (SwiftUI dropped some device symbols).
private struct Symbol: View {
    let name: String
    let size: CGFloat

    var body: some View {
        let config = NSImage.SymbolConfiguration(pointSize: size, weight: .medium)
            .applying(.init(paletteColors: [.white]))
        if let img = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(config) {
            Image(nsImage: img).opacity(0.9)
        }
    }
}
