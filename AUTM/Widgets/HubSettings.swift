import Foundation
import Observation

/// Notch hub preferences (Swift-only; Settings › Notch). Saved in UserDefaults.
@Observable
final class HubSettings {
    /// Tabs hidden from the bar. Home is always shown.
    var hiddenTabs: Set<WidgetID> {
        didSet { UserDefaults.standard.set(hiddenTabs.map(\.rawValue), forKey: Self.hiddenKey) }
    }
    /// City for the weather; empty = use this Mac's location.
    var weatherCity: String {
        didSet { UserDefaults.standard.set(weatherCity, forKey: Self.cityKey) }
    }
    var fahrenheit: Bool {
        didSet { UserDefaults.standard.set(fahrenheit, forKey: Self.unitKey) }
    }
    /// Music art, timers, meetings and charging in the closed notch.
    var liveActivities: Bool {
        didSet { UserDefaults.standard.set(liveActivities, forKey: Self.liveKey) }
    }
    /// Clef reads short answers aloud for spoken requests.
    var speakAnswers: Bool {
        didSet { UserDefaults.standard.set(speakAnswers, forKey: Self.speakKey) }
    }

    /// AI Usage: also ask Anthropic / GitHub for plan limits with the CLIs' own sign-in (off by default).
    var cloudUsage: Bool {
        didSet { UserDefaults.standard.set(cloudUsage, forKey: Self.cloudKey) }
    }
    /// Closed notch: a meeting shows this many minutes before it starts.
    var meetingLead: Int {
        didSet { UserDefaults.standard.set(meetingLead, forKey: Self.leadKey) }
    }
    /// Now Playing: tint the player with the album art's colors.
    var artworkTint: Bool {
        didSet { UserDefaults.standard.set(artworkTint, forKey: Self.tintKey) }
    }

    /// Now Playing: synced lyrics from LRCLIB (sends the song's title, artist, album and length).
    var lyrics: Bool {
        didSet { UserDefaults.standard.set(lyrics, forKey: Self.lyricsKey) }
    }

    /// The player, a running timer and the notch on the lock screen.
    var lockScreen: Bool {
        didSet { UserDefaults.standard.set(lockScreen, forKey: Self.lockKey) }
    }

    /// Your own order for the tabs (Settings › Notch › Widgets); tabs not in it keep their place after it.
    var tabOrder: [WidgetID] {
        didSet { UserDefaults.standard.set(tabOrder.map(\.rawValue), forKey: Self.orderKey) }
    }

    var tabs: [WidgetID] {
        if Appearance.shared.layout == .droppy { return WidgetID.droppyTabs }
        let shown = WidgetID.tabs.filter { $0 == .home || !hiddenTabs.contains($0) }
        let ordered = tabOrder.filter(shown.contains)
        return ordered + shown.filter { !ordered.contains($0) }
    }

    /// Move a tab one place earlier in the bar.
    func moveUp(_ tab: WidgetID) {
        var order = tabOrder.filter(WidgetID.tabs.contains)
        order += WidgetID.tabs.filter { !order.contains($0) }
        guard let i = order.firstIndex(of: tab), i > 1 else { return }       // Home stays first
        order.swapAt(i, i - 1)
        tabOrder = order
    }

    /// Everything in the Grid tab: every widget but Home and the ones in the bar.
    var gridTabs: [WidgetID] {
        WidgetID.tabs.filter { !WidgetID.droppyTabs.contains($0) && !hiddenTabs.contains($0) }
    }

    private static let hiddenKey = "AUTMHubHiddenTabs"
    private static let cityKey = "AUTMWeatherCity"
    private static let unitKey = "AUTMWeatherFahrenheit"
    private static let liveKey = "AUTMLiveActivities"
    private static let speakKey = "AUTMSpeakAnswers"
    private static let cloudKey = "AUTMCloudUsage"
    private static let leadKey = "AUTMMeetingLead"
    private static let tintKey = "AUTMArtworkTint"
    private static let lyricsKey = "AUTMLyrics"
    private static let orderKey = "AUTMHubTabOrder"
    private static let lockKey = "AUTMLockScreen"

    init() {
        let d = UserDefaults.standard
        hiddenTabs = Set((d.stringArray(forKey: Self.hiddenKey) ?? []).compactMap(WidgetID.init(rawValue:)))
        weatherCity = d.string(forKey: Self.cityKey) ?? ""
        fahrenheit = d.object(forKey: Self.unitKey) as? Bool
            ?? (Locale.current.measurementSystem == .us)
        liveActivities = d.object(forKey: Self.liveKey) as? Bool ?? true
        speakAnswers = d.object(forKey: Self.speakKey) as? Bool ?? true
        cloudUsage = d.bool(forKey: Self.cloudKey)
        meetingLead = d.object(forKey: Self.leadKey) as? Int ?? 10
        artworkTint = d.object(forKey: Self.tintKey) as? Bool ?? true
        lyrics = d.object(forKey: Self.lyricsKey) as? Bool ?? true
        lockScreen = d.object(forKey: Self.lockKey) as? Bool ?? true
        tabOrder = (d.stringArray(forKey: Self.orderKey) ?? []).compactMap(WidgetID.init(rawValue:))
    }
}
