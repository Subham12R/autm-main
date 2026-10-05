import CoreLocation
import Foundation
import Observation

struct WeatherDay: Identifiable, Equatable {
    var id: Date { date }
    let date: Date
    let code: Int
    let high: Double
    let low: Double
}

struct WeatherHour: Identifiable, Equatable {
    var id: Date { date }
    let date: Date
    let temperature: Double
    let code: Int
    let isDay: Bool
    let rain: Int                    // % chance
}

struct WeatherNow: Equatable {
    let city: String
    let temperature: Double
    let code: Int
    let isDay: Bool
    let days: [WeatherDay]
    let fetched: Date
    var feelsLike: Double = 0
    var humidity: Int = 0
    var wind: Double = 0             // km/h, or mph in Fahrenheit
    var pressure: Int = 0            // hPa
    var uv: Double = 0               // today's max
    var rainChance: Int = 0          // today's max, %
    var sunrise: Date?
    var sunset: Date?
    var hours: [WeatherHour] = []    // the next 12 hours
}

/// Weather from Open-Meteo (free, no key). Where: the city from Settings, else this Mac's location.
@Observable
final class WeatherStore: NSObject, CLLocationManagerDelegate {
    enum Status: Equatable { case idle, loading, needsLocation, failed(String), ready }

    private(set) var now: WeatherNow?
    private(set) var status: Status = .idle

    @ObservationIgnored private let settings: HubSettings
    @ObservationIgnored private var manager: CLLocationManager?
    @ObservationIgnored private var located: ((CLLocation?) -> Void)?
    @ObservationIgnored private var lastKey = ""

    init(settings: HubSettings) {
        self.settings = settings
    }

    /// Fetch if the data is missing, stale (30 min) or for another place/unit.
    func refreshIfNeeded() async {
        let key = "\(settings.weatherCity)|\(settings.fahrenheit)"
        if let now, key == lastKey, Date.now.timeIntervalSince(now.fetched) < 30 * 60 { return }
        await refresh()
    }

    func refresh() async {
        guard status != .loading else { return }
        status = .loading
        lastKey = "\(settings.weatherCity)|\(settings.fahrenheit)"
        do {
            guard let place = try await place() else {
                status = .needsLocation
                return
            }
            now = try await Self.forecast(lat: place.lat, lon: place.lon, city: place.name,
                                          fahrenheit: settings.fahrenheit)
            status = .ready
        } catch {
            status = .failed("Couldn't load the weather")
            NSLog("weather: \(error)")
        }
    }

    /// Ask for location access (button on the widget).
    func requestLocation() {
        let m = manager ?? CLLocationManager()
        manager = m
        m.delegate = self
        m.requestWhenInUseAuthorization()
        Task { await refresh() }
    }

    var summary: String {
        guard let now else { return "I couldn't get the weather" }
        let unit = settings.fahrenheit ? "°F" : "°"
        var s = "\(Int(now.temperature.rounded()))\(unit) and \(Self.describe(now.code).lowercased()) in \(now.city)"
        if let today = now.days.first {
            s += ", high of \(Int(today.high.rounded())), low of \(Int(today.low.rounded()))"
        }
        return s
    }

    // MARK: where

    private func place() async throws -> (lat: Double, lon: Double, name: String)? {
        let city = settings.weatherCity.trimmingCharacters(in: .whitespaces)
        if !city.isEmpty { return try await Self.geocode(city) }
        guard let loc = await currentLocation() else { return nil }
        let marks = try? await CLGeocoder().reverseGeocodeLocation(loc)
        // the town, not the district ("Barasat", not "North Twenty Four Parganas")
        let mark = marks?.first
        let raw = mark?.locality.flatMap { $0.count <= 18 ? $0 : nil }
            ?? mark?.subLocality ?? mark?.locality ?? mark?.subAdministrativeArea ?? "Here"
        let name = raw.replacingOccurrences(of: #"\s+\d+$"#, with: "", options: .regularExpression)   // "Barasat 1" -> "Barasat"
        return (loc.coordinate.latitude, loc.coordinate.longitude, name)
    }

    private func currentLocation() async -> CLLocation? {
        let m = manager ?? CLLocationManager()
        manager = m
        m.delegate = self
        m.desiredAccuracy = kCLLocationAccuracyKilometer
        switch m.authorizationStatus {
        case .denied, .restricted: return nil
        case .notDetermined:
            m.requestWhenInUseAuthorization()
            try? await Task.sleep(for: .seconds(1))
            if m.authorizationStatus == .notDetermined { return nil }
        default: break
        }
        if let loc = m.location, Date.now.timeIntervalSince(loc.timestamp) < 3600 { return loc }
        return await withCheckedContinuation { (c: CheckedContinuation<CLLocation?, Never>) in
            var resumed = false
            located = { loc in
                guard !resumed else { return }
                resumed = true
                c.resume(returning: loc)
            }
            m.requestLocation()
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(10))
                self?.located?(nil)
            }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        let loc = locations.last
        Task { @MainActor in self.located?(loc) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in self.located?(nil) }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor in
            let s = manager.authorizationStatus
            if self.status == .needsLocation, s != .notDetermined, s != .denied, s != .restricted {
                await self.refresh()
            }
        }
    }

    // MARK: Open-Meteo

    private struct GeoReply: Decodable {
        struct R: Decodable { let latitude: Double; let longitude: Double; let name: String }
        let results: [R]?
    }

    private static func geocode(_ city: String) async throws -> (lat: Double, lon: Double, name: String)? {
        var c = URLComponents(string: "https://geocoding-api.open-meteo.com/v1/search")!
        c.queryItems = [.init(name: "name", value: city), .init(name: "count", value: "1")]
        let (data, _) = try await URLSession.shared.data(from: c.url!)
        guard let r = try JSONDecoder().decode(GeoReply.self, from: data).results?.first else { return nil }
        return (r.latitude, r.longitude, r.name)
    }

    private struct ForecastReply: Decodable {
        struct Current: Decodable {
            let temperature_2m: Double; let weather_code: Int; let is_day: Int
            let apparent_temperature: Double?; let relative_humidity_2m: Double?
            let wind_speed_10m: Double?; let pressure_msl: Double?
        }
        struct Daily: Decodable {
            let time: [String]
            let weather_code: [Int]
            let temperature_2m_max: [Double]
            let temperature_2m_min: [Double]
            let uv_index_max: [Double?]?
            let precipitation_probability_max: [Int?]?
            let sunrise: [String]?
            let sunset: [String]?
        }
        struct Hourly: Decodable {
            let time: [String]
            let temperature_2m: [Double]
            let weather_code: [Int]
            let is_day: [Int]
            let precipitation_probability: [Int?]?
        }
        let current: Current
        let daily: Daily
        let hourly: Hourly?
    }

    private static func forecast(lat: Double, lon: Double, city: String, fahrenheit: Bool) async throws -> WeatherNow {
        var c = URLComponents(string: "https://api.open-meteo.com/v1/forecast")!
        c.queryItems = [
            .init(name: "latitude", value: String(lat)),
            .init(name: "longitude", value: String(lon)),
            .init(name: "current", value: "temperature_2m,weather_code,is_day,apparent_temperature,relative_humidity_2m,wind_speed_10m,pressure_msl"),
            .init(name: "daily", value: "weather_code,temperature_2m_max,temperature_2m_min,uv_index_max,precipitation_probability_max,sunrise,sunset"),
            .init(name: "hourly", value: "temperature_2m,weather_code,is_day,precipitation_probability"),
            .init(name: "wind_speed_unit", value: fahrenheit ? "mph" : "kmh"),
            .init(name: "timezone", value: "auto"),
            .init(name: "forecast_days", value: "7"),
            .init(name: "temperature_unit", value: fahrenheit ? "fahrenheit" : "celsius"),
        ]
        let (data, _) = try await URLSession.shared.data(from: c.url!)
        let r = try JSONDecoder().decode(ForecastReply.self, from: data)
        let parse = DateFormatter()
        parse.dateFormat = "yyyy-MM-dd"
        let days = r.daily.time.indices.compactMap { i -> WeatherDay? in
            guard let date = parse.date(from: r.daily.time[i]) else { return nil }
            return WeatherDay(date: date, code: r.daily.weather_code[i],
                              high: r.daily.temperature_2m_max[i], low: r.daily.temperature_2m_min[i])
        }
        let stamp = DateFormatter()
        stamp.dateFormat = "yyyy-MM-dd'T'HH:mm"
        let hourStart = Calendar.current.dateInterval(of: .hour, for: .now)?.start ?? .now
        var hours: [WeatherHour] = []
        if let h = r.hourly {
            for i in h.time.indices {
                guard let d = stamp.date(from: h.time[i]), d >= hourStart else { continue }
                hours.append(WeatherHour(date: d, temperature: h.temperature_2m[i], code: h.weather_code[i],
                                         isDay: h.is_day[i] == 1, rain: h.precipitation_probability?[i] ?? 0))
                if hours.count == 12 { break }
            }
        }
        var now = WeatherNow(city: city, temperature: r.current.temperature_2m, code: r.current.weather_code,
                             isDay: r.current.is_day == 1, days: days, fetched: .now)
        now.feelsLike = r.current.apparent_temperature ?? r.current.temperature_2m
        now.humidity = Int(r.current.relative_humidity_2m ?? 0)
        now.wind = r.current.wind_speed_10m ?? 0
        now.pressure = Int(r.current.pressure_msl ?? 0)
        now.uv = r.daily.uv_index_max?.first.flatMap { $0 } ?? 0
        now.rainChance = r.daily.precipitation_probability_max?.first.flatMap { $0 } ?? 0
        now.sunrise = r.daily.sunrise?.first.flatMap { stamp.date(from: $0) }
        now.sunset = r.daily.sunset?.first.flatMap { stamp.date(from: $0) }
        now.hours = hours
        return now
    }

    // MARK: WMO weather codes

    static func symbol(_ code: Int, day: Bool = true) -> String {
        switch code {
        case 0: day ? "sun.max.fill" : "moon.stars.fill"
        case 1, 2: day ? "cloud.sun.fill" : "cloud.moon.fill"
        case 3: "cloud.fill"
        case 45, 48: "cloud.fog.fill"
        case 51...57: "cloud.drizzle.fill"
        case 61...67, 80...82: "cloud.rain.fill"
        case 71...77, 85, 86: "cloud.snow.fill"
        case 95...99: "cloud.bolt.rain.fill"
        default: "cloud.fill"
        }
    }

    static func describe(_ code: Int) -> String {
        switch code {
        case 0: "Clear"
        case 1: "Mostly clear"
        case 2: "Partly cloudy"
        case 3: "Cloudy"
        case 45, 48: "Foggy"
        case 51...57: "Drizzle"
        case 61...67: "Rain"
        case 71...77: "Snow"
        case 80...82: "Showers"
        case 85, 86: "Snow showers"
        case 95...99: "Thunderstorms"
        default: "Cloudy"
        }
    }
}
