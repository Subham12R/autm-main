import SwiftUI

/// Weather: now and how it feels on top, the details that decide what to wear in a row, then the
/// next hours (or the week) along the bottom.
struct WeatherWidget: View {
    let store: WeatherStore
    let settings: HubSettings
    @State private var week = false

    var body: some View {
        if let w = store.now {
            VStack(spacing: 7) {
                HStack(alignment: .top) {
                    HStack(alignment: .center, spacing: 12) {
                        WeatherIcon(code: w.code, day: w.isDay, size: 30)
                        VStack(alignment: .leading, spacing: 0) {
                            Text("\(Int(w.temperature.rounded()))°")
                                .font(.system(size: 34, weight: .light).monospacedDigit())
                                .tracking(-1.5)
                                .foregroundStyle(Glass.text)
                            Text("\(WeatherStore.describe(w.code)) · \(w.city)")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(Glass.text.opacity(0.8))
                                .lineLimit(1)
                        }
                    }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 3) {
                        Text("Feels like \(Int(w.feelsLike.rounded()))°")
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundStyle(Glass.text)
                        if let d = w.days.first {
                            Text("H:\(Int(d.high.rounded()))°  L:\(Int(d.low.rounded()))°")
                                .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                                .foregroundStyle(Glass.muted)
                        }
                        HStack(spacing: 8) {
                            if let r = w.sunrise { sun("sunrise.fill", r) }
                            if let s = w.sunset { sun("sunset.fill", s) }
                        }
                    }
                }
                HStack(spacing: 0) {
                    stat("humidity.fill", "Humidity", "\(w.humidity)%")
                    stat("wind", "Wind", "\(Int(w.wind.rounded())) \(settings.fahrenheit ? "mph" : "km/h")")
                    stat("sun.max.fill", "UV", String(format: "%.0f", w.uv))
                    stat("umbrella.fill", "Rain", "\(w.rainChance)%")
                    stat("gauge.with.dots.needle.50percent", "Pressure", "\(w.pressure) hPa")
                }
                .padding(.vertical, 5)
                .glassCard(radius: 11)
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 10) {
                        toggle("Hourly", on: !week) { week = false }
                        toggle("7 days", on: week) { week = true }
                    }
                    HStack(spacing: 0) {
                        if week {
                            ForEach(Array(w.days.prefix(7).enumerated()), id: \.element.id) { i, d in
                                column(i == 0 ? "Today" : d.date.formatted(.dateTime.weekday(.abbreviated)),
                                       code: d.code, day: true, value: "\(Int(d.high.rounded()))°",
                                       sub: "\(Int(d.low.rounded()))°")
                            }
                        } else {
                            ForEach(Array(w.hours.prefix(12).enumerated()), id: \.element.id) { i, h in
                                column(i == 0 ? "Now" : h.date.formatted(.dateTime.hour(.defaultDigits(amPM: .narrow))),
                                       code: h.code, day: h.isDay, value: "\(Int(h.temperature.rounded()))°",
                                       sub: w.hours.contains { $0.rain >= 20 } ? (h.rain >= 20 ? "\(h.rain)%" : " ") : nil)
                            }
                        }
                    }
                }
            }
            .frame(maxHeight: .infinity)
            .animation(Theme.textSwap, value: week)
        } else {
            switch store.status {
            case .needsLocation:
                HubEmpty(symbol: "location.slash", text: "Allow location, or set a city in Settings › Weather",
                         button: "Use my location") { store.requestLocation() }
            case .failed(let message):
                HubEmpty(symbol: "cloud.slash", text: message, button: "Try again") {
                    Task { await store.refresh() }
                }
            default:
                HubEmpty(symbol: "cloud.sun", text: "Checking the sky…")
            }
        }
    }

    private func sun(_ symbol: String, _ date: Date) -> some View {
        HStack(spacing: 3) {
            Image(systemName: symbol).symbolRenderingMode(.multicolor).font(.system(size: 10))
            Text(date.formatted(date: .omitted, time: .shortened))
                .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                .foregroundStyle(Glass.muted)
        }
    }

    private func stat(_ symbol: String, _ label: String, _ value: String) -> some View {
        VStack(spacing: 2) {
            HStack(spacing: 4) {
                Image(systemName: symbol).font(.system(size: 9.5, weight: .semibold))
                Text(label).font(.system(size: 10, weight: .semibold))
            }
            .foregroundStyle(Glass.faint)
            Text(value)
                .font(.system(size: 12.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(Glass.text)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .frame(maxWidth: .infinity)
    }

    private func toggle(_ title: String, on: Bool, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 10.5, weight: .bold))
                .foregroundStyle(on ? Glass.text : Glass.faint)
        }
        .buttonStyle(.plain)
    }

    private func column(_ top: String, code: Int, day: Bool, value: String, sub: String?) -> some View {
        VStack(spacing: 3) {
            Text(top)
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(Glass.muted)
            WeatherIcon(code: code, day: day, size: 13)
                .frame(height: 16)
            Text(value)
                .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(Glass.text)
            if let sub {
                Text(sub)
                    .font(.system(size: 9, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Color(red: 0.45, green: 0.75, blue: 1.0))
            }
        }
        .frame(maxWidth: .infinity)
    }
}

/// Weather symbol in two tones: white cloud, warm sun, cool rain/snow, white moon. Drawn through
/// AppKit's palette configuration: SwiftUI's palette mode dropped `sun.max.fill` inside the forecast row.
struct WeatherIcon: View {
    let code: Int
    var day = true
    let size: CGFloat

    private static let sun = NSColor(red: 1.0, green: 0.80, blue: 0.24, alpha: 1)
    private static let water = NSColor(red: 0.45, green: 0.75, blue: 1.0, alpha: 1)

    var body: some View {
        let name = WeatherStore.symbol(code, day: day)
        let accent: NSColor = name.contains("sun") || name.contains("bolt") ? Self.sun
            : name.contains("moon") ? .white : Self.water
        let config = NSImage.SymbolConfiguration(pointSize: size, weight: .regular)
            .applying(.init(paletteColors: [name.hasPrefix("cloud") ? .white : accent, accent]))
        if let image = NSImage(systemSymbolName: name, accessibilityDescription: WeatherStore.describe(code))?
            .withSymbolConfiguration(config) {
            Image(nsImage: image)
        }
    }
}
