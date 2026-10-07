import SwiftUI

/// CPU, memory, disk, network and battery as a row of chart cards, live while the tab is open.
struct SystemWidget: View {
    let store: SystemStore

    private static let violet = Color(red: 0.55, green: 0.45, blue: 1.0)
    private static let blue = Color(red: 0.35, green: 0.55, blue: 1.0)

    var body: some View {
        HStack(spacing: 8) {
            card("cpu", "CPU") {
                big("\(Int(store.cpu * 100))%")
                AreaChart(values: store.cpuHistory, tint: Self.violet)
                caption(store.chip.replacingOccurrences(of: "Apple ", with: ""))
            }
            card("memorychip", "Memory") {
                let used = Double(store.memoryUsed) / Double(max(store.memoryTotal, 1))
                big("\(Int(used * 100))%")
                DotMatrix(value: used, tint: Self.blue)
                caption("\(SystemStore.bytes(store.memoryUsed)) of \(SystemStore.bytes(store.memoryTotal))")
            }
            card("internaldrive", "Disk") {
                let used = store.diskTotal > 0 ? 1 - Double(store.diskFree) / Double(store.diskTotal) : 0
                big("\(Int(used * 100))%")
                Donut(value: used, tint: Self.blue)
                    .frame(width: 46, height: 46)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                caption("\(SystemStore.bytes(UInt64(max(store.diskFree, 0)))) free")
            }
            card("network", "Network") {
                Bars(values: store.inHistory, tint: Glass.accent).frame(maxHeight: .infinity)
                Bars(values: store.outHistory, tint: Self.violet).frame(height: 16)
                HStack(spacing: 6) {
                    Text("↓ " + SystemStore.compactRate(store.netIn)).foregroundStyle(Glass.accent)
                    Text("↑ " + SystemStore.compactRate(store.netOut)).foregroundStyle(Self.violet)
                }
                .font(.system(size: 9.5, weight: .semibold).monospacedDigit())
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            }
            card(store.battery?.charging == true ? "battery.100.bolt" : "battery.75", "Battery") {
                if let b = store.battery {
                    let tint = b.percent <= 20 && !b.charging ? Glass.rose : b.charging ? Glass.accent : Self.blue
                    big("\(b.percent)%")
                    if store.devices.isEmpty {
                        BatteryGlyph(level: Double(b.percent) / 100, charging: b.charging, tint: tint)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        DeviceRings(mac: b, devices: store.devices)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    }
                    caption(b.charging ? "Charging" : b.pluggedIn ? "Plugged in" : "On battery")
                } else {
                    big("AC")
                    Spacer(minLength: 0)
                    caption("No battery")
                }
            }
        }
        .onAppear { store.watch() }
        .onDisappear { store.unwatch() }
    }

    private func card<C: View>(_ symbol: String, _ title: String, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 5) {
                Image(systemName: symbol).font(.system(size: 9.5, weight: .semibold))
                Text(title).font(.system(size: 11, weight: .semibold))
            }
            .foregroundStyle(Glass.muted)
            content()
        }
        .padding(10)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .glassCard(radius: 14)
    }

    private func big(_ text: String) -> some View {
        Text(text)
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .font(.system(size: 22, weight: .semibold).monospacedDigit())
            .tracking(-0.6)
            .foregroundStyle(Glass.text)
            .contentTransition(.numericText())
            .animation(.easeOut(duration: 0.3), value: text)
    }

    private func caption(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 10, weight: .medium))
            .foregroundStyle(Glass.faint)
            .lineLimit(1)
            .minimumScaleFactor(0.8)
    }
}

/// Filled line chart, 0...1 (or scaled to its max when `floor` is nil).
private struct AreaChart: View {
    let values: [Double]
    let tint: Color
    var floor: Double? = 0

    var body: some View {
        GeometryReader { g in
            let vs = values.isEmpty ? [0, 0] : values.count == 1 ? values + values : values
            let top = floor == nil ? max(vs.max() ?? 1, 0.01) : 1
            let pts = vs.enumerated().map { i, v in
                CGPoint(x: g.size.width * CGFloat(i) / CGFloat(vs.count - 1),
                        y: g.size.height * (1 - CGFloat(min(v / top, 1))))
            }
            ZStack {
                Path { p in
                    p.move(to: CGPoint(x: 0, y: g.size.height))
                    pts.forEach { p.addLine(to: $0) }
                    p.addLine(to: CGPoint(x: g.size.width, y: g.size.height))
                }
                .fill(LinearGradient(colors: [tint.opacity(0.45), tint.opacity(0.02)], startPoint: .top, endPoint: .bottom))
                Path { p in p.addLines(pts) }
                    .stroke(tint, style: StrokeStyle(lineWidth: 1.4, lineCap: .round, lineJoin: .round))
            }
        }
        .frame(maxHeight: .infinity)
    }
}

/// Vertical bars scaled to the busiest moment (network).
private struct Bars: View {
    let values: [Double]
    let tint: Color

    var body: some View {
        GeometryReader { g in
            let vs = Array(values.suffix(24))
            let top = max(vs.max() ?? 1, 1)
            HStack(alignment: .bottom, spacing: 1.5) {
                ForEach(Array(vs.enumerated()), id: \.offset) { _, v in
                    Capsule()
                        .fill(tint.opacity(0.85))
                        .frame(height: max(1.5, g.size.height * CGFloat(v / top)))
                }
            }
            .frame(maxHeight: .infinity, alignment: .bottom)
        }
    }
}

/// A grid of dots, the used share lit (memory).
private struct DotMatrix: View {
    let value: Double
    let tint: Color

    var body: some View {
        let cols = 10, rows = 5
        let lit = Int((value * Double(cols * rows)).rounded())
        VStack(spacing: 3) {
            ForEach(0..<rows, id: \.self) { r in
                HStack(spacing: 3) {
                    ForEach(0..<cols, id: \.self) { c in
                        Circle()
                            .fill((rows - 1 - r) * cols + c < lit ? tint : .white.opacity(0.1))
                            .frame(width: 5, height: 5)
                    }
                }
            }
        }
        .frame(maxHeight: .infinity)
        .animation(.easeOut(duration: 0.4), value: lit)
    }
}

/// A battery drawn to its level, with a bolt while charging.
private struct BatteryGlyph: View {
    let level: Double
    let charging: Bool
    let tint: Color

    var body: some View {
        HStack(spacing: 2) {
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(.white.opacity(0.3), lineWidth: 1.5)
                GeometryReader { g in
                    RoundedRectangle(cornerRadius: 3.5, style: .continuous)
                        .fill(LinearGradient(colors: [tint, tint.opacity(0.7)], startPoint: .top, endPoint: .bottom))
                        .frame(width: max(4, (g.size.width - 6) * min(max(level, 0), 1)))
                        .padding(3)
                }
                if charging {
                    Image(systemName: "bolt.fill")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(.white)
                        .frame(maxWidth: .infinity)
                }
            }
            .frame(width: 64, height: 30)
            RoundedRectangle(cornerRadius: 1.5).fill(.white.opacity(0.3)).frame(width: 3, height: 10)
        }
    }
}

/// This Mac and connected Bluetooth devices as battery rings (AirPods: left, right, case).
private struct DeviceRings: View {
    let mac: BatteryInfo
    let devices: [DeviceBattery]

    var body: some View {
        let rings = [DeviceBattery.Part(label: "Mac", percent: mac.percent, symbol: "laptopcomputer")]
            + devices.flatMap(\.parts)
        let shown = Array(rings.prefix(4))
        LazyVGrid(columns: [GridItem(.fixed(38), spacing: 6), GridItem(.fixed(38), spacing: 6)], spacing: 6) {
            ForEach(Array(shown.enumerated()), id: \.offset) { _, part in
                ZStack {
                    Circle().stroke(.white.opacity(0.1), lineWidth: 3.5)
                    Circle()
                        .trim(from: 0, to: Double(part.percent) / 100)
                        .stroke(part.percent <= 20 ? Glass.rose : Color(red: 0.30, green: 0.85, blue: 0.40),
                                style: StrokeStyle(lineWidth: 3.5, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                    Image(systemName: part.symbol)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(.white.opacity(0.85))
                }
                .frame(width: 34, height: 34)
                .help("\(part.label.isEmpty ? "" : part.label + " ")\(part.percent)%")
            }
        }
    }
}

/// Ring gauge (disk).
private struct Donut: View {
    let value: Double
    let tint: Color

    var body: some View {
        ZStack {
            Circle().stroke(.white.opacity(0.1), lineWidth: 6)
            Circle()
                .trim(from: 0, to: min(max(value, 0), 1))
                .stroke(LinearGradient(colors: [tint, tint.opacity(0.6)], startPoint: .top, endPoint: .bottom),
                        style: StrokeStyle(lineWidth: 6, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
    }
}
