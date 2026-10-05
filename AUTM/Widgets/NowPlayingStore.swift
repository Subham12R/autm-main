import AppKit
import Foundation
import Observation
import SwiftUI

struct LyricLine: Identifiable, Equatable {
    let id: Int
    let time: TimeInterval          // seconds into the track (0 for unsynced lyrics)
    let text: String
}

struct Track: Equatable {
    var title: String
    var artist: String
    var album: String
    var duration: TimeInterval
    var source: NowPlayingStore.Player
}

/// What Spotify or Music is playing, via their AppleScript dictionaries (MediaRemote is closed to
/// third-party apps). Updates come from the players' own distributed notifications, so there is
/// no polling; the position is extrapolated between updates.
@Observable
final class NowPlayingStore {
    enum Player: String {
        case spotify = "com.spotify.client"
        case music = "com.apple.Music"

        var name: String { self == .spotify ? "Spotify" : "Music" }
        var scriptName: String { self == .spotify ? "Spotify" : "Music" }
    }

    private(set) var track: Track?
    private(set) var playing = false
    private(set) var artwork: NSImage? {
        didSet {
            let px = artwork.map(Self.pixels(of:)) ?? []
            palette = px.map { Color(red: $0.0, green: $0.1, blue: $0.2) }
            accent = Self.accent(from: px)
        }
    }
    /// Colors from the artwork (corners, light to dark) for the player's backdrop.
    private(set) var palette: [Color] = []
    /// The artwork's most vivid color, lifted so it reads on black (scrubber, play button, bars).
    private(set) var accent: Color = .white
    /// Synced lyrics when LRCLIB has them (lrclib.net: open, no key); plain lines otherwise.
    private(set) var lyrics: [LyricLine] = []
    private(set) var lyricsSynced = false
    /// Still looking for this song's lyrics.
    private(set) var lyricsLoading = false
    /// Other songs with this title on LRCLIB (when nothing matched): pick one to use its lyrics.
    private(set) var lyricCandidates: [LyricCandidate] = []

    struct LyricCandidate: Identifiable, Equatable {
        let id: Int
        let title: String
        let artist: String
        let duration: Double
        let synced: Bool
        let raw: [String: String]        // syncedLyrics / plainLyrics
    }
    @ObservationIgnored var lyricsEnabled: () -> Bool = { true }
    @ObservationIgnored private var lyricsKey = ""
    private(set) var shuffle = false
    private(set) var looping = false
    /// The song is a favourite (Music only; Spotify keeps Likes to itself).
    private(set) var favorited = false
    /// What plays next (Music: the rest of the playlist; Spotify doesn't share its queue).
    private(set) var upNext: [QueueItem] = []

    struct QueueItem: Identifiable, Equatable {
        let id: String                   // the track's persistent ID
        let title: String
        let artist: String
    }
    /// Position at `positionAt`; use `position(at:)` for "now".
    private(set) var position: TimeInterval = 0
    private(set) var positionAt = Date.now

    @ObservationIgnored private var observers: [NSObjectProtocol] = []
    @ObservationIgnored private var artworkKey = ""
    @ObservationIgnored private var started = false
    @ObservationIgnored private let queue = DispatchQueue(label: "autm.nowplaying")

    func start() {
        guard !started else { return }
        started = true
        let center = DistributedNotificationCenter.default()
        for (name, player) in [("com.spotify.client.PlaybackStateChanged", Player.spotify),
                               ("com.apple.Music.playerInfo", Player.music)] {
            observers.append(center.addObserver(forName: .init(name), object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.refresh(prefer: player) }
            })
        }
        refresh()
    }

    func position(at date: Date) -> TimeInterval {
        guard let track else { return 0 }
        let p = playing ? position + date.timeIntervalSince(positionAt) : position
        return min(max(p, 0), track.duration)
    }

    // MARK: controls

    func playPause() { command("playpause") }
    func next() { command("next track") }
    func previous() { command("previous track") }

    func seek(to seconds: TimeInterval) {
        guard let p = track?.source else { return }
        position = seconds
        positionAt = .now
        run("tell application \"\(p.scriptName)\" to set player position to \(seconds)") { [weak self] _ in
            self?.refresh(prefer: p)
        }
    }

    func toggleShuffle() {
        guard let p = track?.source else { return }
        shuffle.toggle()
        let prop = p == .spotify ? "shuffling" : "shuffle enabled"
        run("tell application \"\(p.scriptName)\" to set \(prop) to \(shuffle)") { _ in }
    }

    func toggleRepeat() {
        guard let p = track?.source else { return }
        looping.toggle()
        let set = p == .spotify ? "set repeating to \(looping)" : "set song repeat to \(looping ? "all" : "off")"
        run("tell application \"\(p.scriptName)\" to \(set)") { _ in }
    }

    var canFavorite: Bool { track?.source == .music }
    var hasQueue: Bool { track?.source == .music }

    func toggleFavorite() {
        guard track?.source == .music else { return }
        favorited.toggle()
        run("tell application \"Music\" to set favorited of current track to \(favorited)") { _ in }
    }

    /// The next few songs of the playlist Music is playing.
    func loadQueue() {
        guard track?.source == .music else { upNext = []; return }
        run("""
            tell application "Music"
                set out to {}
                try
                    set pl to current playlist
                    set i to index of current track
                    set n to count of tracks of pl
                    set last to i + 8
                    if last > n then set last to n
                    repeat with k from (i + 1) to last
                        set t to track k of pl
                        set end of out to {persistent ID of t, name of t, artist of t}
                    end repeat
                end try
                return out
            end tell
            """) { [weak self] d in
            guard let self, let d else { return }
            var items: [QueueItem] = []
            for i in stride(from: 1, through: min(d.numberOfItems, 8), by: 1) {
                guard let row = d.atIndex(i), row.numberOfItems >= 3 else { continue }
                items.append(QueueItem(id: row.atIndex(1)?.stringValue ?? "\(i)", title: row.atIndex(2)?.stringValue ?? "",
                                       artist: row.atIndex(3)?.stringValue ?? ""))
            }
            self.upNext = items
        }
    }

    /// Jump to a song in Up Next.
    func play(_ item: QueueItem) {
        run("tell application \"Music\" to play (first track of current playlist whose persistent ID is \"\(item.id)\")") { [weak self] _ in
            self?.refresh(prefer: .music)
            self?.loadQueue()
        }
    }

    private func command(_ verb: String) {
        guard let p = track?.source ?? running.first else { return }
        if verb == "playpause" { playing.toggle(); position = position(at: .now); positionAt = .now }
        run("tell application \"\(p.scriptName)\" to \(verb)") { [weak self] _ in self?.refresh(prefer: p) }
    }

    /// The player app's icon (badge on the card).
    var appIcon: NSImage? {
        guard let p = track?.source,
              let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: p.rawValue) else { return nil }
        return NSWorkspace.shared.icon(forFile: url.path)
    }

    static func accent(from px: [(Double, Double, Double)]) -> Color {
        guard let best = px.max(by: { saturation($0) < saturation($1) }) else { return .white }
        let c = NSColor(red: best.0, green: best.1, blue: best.2, alpha: 1)
        var h: CGFloat = 0, s: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        c.usingColorSpace(.deviceRGB)?.getHue(&h, saturation: &s, brightness: &b, alpha: &a)
        if s < 0.12 { return Color(white: 0.92) }                 // grey artwork: plain white
        return Color(hue: h, saturation: min(max(s, 0.45), 0.85), brightness: max(b, 0.85))
    }

    private static func saturation(_ p: (Double, Double, Double)) -> Double {
        let mx = max(p.0, p.1, p.2), mn = min(p.0, p.1, p.2)
        return mx == 0 ? 0 : (mx - mn) / mx
    }

    /// Average color of each quarter of the image, brightest first.
    static func pixels(of image: NSImage) -> [(Double, Double, Double)] {
        guard let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil),
              let ctx = CGContext(data: nil, width: 2, height: 2, bitsPerComponent: 8, bytesPerRow: 8,
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return [] }
        ctx.interpolationQuality = .medium
        ctx.draw(cg, in: CGRect(x: 0, y: 0, width: 2, height: 2))
        guard let data = ctx.data?.assumingMemoryBound(to: UInt8.self) else { return [] }
        let px = (0..<4).map { i in (Double(data[i * 4]) / 255, Double(data[i * 4 + 1]) / 255, Double(data[i * 4 + 2]) / 255) }
        return px.sorted { ($0.0 + $0.1 + $0.2) > ($1.0 + $1.1 + $1.2) }
    }

    var summary: String {
        guard let track else { return "Nothing is playing" }
        return "\(playing ? "Playing" : "Paused"): \(track.title) by \(track.artist)"
    }

    // MARK: reading state

    /// Players that are open. Never script a closed one: `tell application` would launch it.
    private var running: [Player] {
        [Player.spotify, .music].filter {
            !NSRunningApplication.runningApplications(withBundleIdentifier: $0.rawValue).isEmpty
        }
    }

    /// Read every open player; show the one that's playing (the one that just changed wins a tie),
    /// else the paused one.
    func refresh(prefer: Player? = nil) {
        let players = running.sorted { a, _ in a == prefer }
        guard !players.isEmpty else { return clear() }
        var states: [(Player, NSAppleEventDescriptor)] = []
        var left = players.count
        for p in players {
            run(Self.stateScript(p)) { [weak self] d in
                if let d, d.numberOfItems >= 7 { states.append((p, d)) }
                left -= 1
                guard left == 0, let self else { return }
                let ordered = players.compactMap { p in states.first { $0.0 == p } }
                guard let pick = ordered.first(where: { Self.isPlaying($0.1) }) ?? ordered.first else {
                    return self.clear()
                }
                self.apply(pick.1, from: pick.0)
            }
        }
    }

    private static func stateScript(_ p: Player) -> String {
        let duration = p == .spotify ? "(duration of t) / 1000" : "duration of t"
        let art = p == .spotify ? "artwork url of t" : "\"\""
        return """
        tell application "\(p.scriptName)"
          if player state is stopped then return {"stopped"}
          set t to current track
          return {player state as text, name of t, artist of t, album of t, \(duration), player position, \(art), \(p == .spotify ? "shuffling, repeating, false" : "shuffle enabled, (song repeat is not off), favorited of t")}
        end tell
        """
    }

    private static func isPlaying(_ d: NSAppleEventDescriptor) -> Bool {
        let state = d.atIndex(1)?.stringValue ?? ""
        return state == "playing" || state == "kPSP"
    }

    private func apply(_ d: NSAppleEventDescriptor, from p: Player) {
        let next = Track(title: d.atIndex(2)?.stringValue ?? "",
                         artist: d.atIndex(3)?.stringValue ?? "",
                         album: d.atIndex(4)?.stringValue ?? "",
                         duration: d.atIndex(5)?.doubleValue ?? 0,
                         source: p)
        let changed = next != track
        if changed {
            track = next
            loadLyrics(next)
        }
        playing = Self.isPlaying(d)
        position = d.atIndex(6)?.doubleValue ?? 0
        positionAt = .now
        if d.numberOfItems >= 9 {
            shuffle = d.atIndex(8)?.booleanValue ?? false
            looping = d.atIndex(9)?.booleanValue ?? false
            favorited = d.atIndex(10)?.booleanValue ?? false
        }
        if changed { if p == .music { loadQueue() } else { upNext = [] } }
        loadArtwork(next, url: d.atIndex(7)?.stringValue)
    }

    /// The current line for `position` (synced lyrics), else nil.
    func lyricIndex(at position: TimeInterval) -> Int? {
        guard lyricsSynced else { return nil }
        return lyrics.lastIndex { $0.time <= position + 0.25 }
    }

    private func loadLyrics(_ t: Track) {
        let key = "\(t.title)|\(t.artist)"
        guard key != lyricsKey else { return }
        lyricsKey = key
        lyrics = []
        lyricsSynced = false
        lyricCandidates = []
        guard lyricsEnabled(), !t.title.isEmpty else { return }
        lyricsLoading = true
        Task { [weak self] in
            let found = await Self.fetchLyrics(t)
            guard let self, self.lyricsKey == key else { return }
            self.lyricsLoading = false
            guard let found else { return }
            self.lyrics = found.lines
            self.lyricsSynced = found.synced
        }
    }

    /// Every song on LRCLIB with this title (other artists, covers, versions), closest length first.
    func searchLyricVersions() {
        guard let t = track else { return }
        let key = lyricsKey
        Task { [weak self] in
            let found = await Self.versions(of: t)
            guard let self, self.lyricsKey == key else { return }
            self.lyricCandidates = found
        }
    }

    /// Use the lyrics of a version you picked.
    func useLyrics(_ c: LyricCandidate) {
        guard let parsed = Self.parse(c.raw) else { return }
        lyrics = parsed.lines
        lyricsSynced = parsed.synced
        lyricCandidates = []
    }

    private static func versions(of t: Track) async -> [LyricCandidate] {
        let title = cleanTitle(t.title)
        let results = await lrclib("search", [.init(name: "q", value: title)]) as? [[String: Any]] ?? []
        return results.enumerated().compactMap { i, r -> LyricCandidate? in
            let raw = ["syncedLyrics": r["syncedLyrics"] as? String, "plainLyrics": r["plainLyrics"] as? String].compactMapValues { $0 }
            guard !raw.isEmpty else { return nil }
            return LyricCandidate(id: (r["id"] as? Int) ?? i, title: r["trackName"] as? String ?? title,
                                  artist: r["artistName"] as? String ?? "", duration: r["duration"] as? Double ?? 0,
                                  synced: raw["syncedLyrics"] != nil, raw: raw)
        }
        .sorted { abs($0.duration - t.duration) < abs($1.duration - t.duration) }
        .prefix(6).map { $0 }
    }

    private static func lrclib(_ path: String, _ items: [URLQueryItem]) async -> Any? {
        var c = URLComponents(string: "https://lrclib.net/api/\(path)")!
        c.queryItems = items
        var req = URLRequest(url: c.url!)
        req.setValue("Autm (macOS notch app)", forHTTPHeaderField: "User-Agent")
        req.timeoutInterval = 8
        guard let (data, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return try? JSONSerialization.jsonObject(with: data)
    }

    private static func cleanTitle(_ title: String) -> String {
        title.replacingOccurrences(of: #"\s*[\(\[](?:from|feat\.?|ft\.?|with)[^\)\]]*[\)\]]"#,
                                   with: "", options: [.regularExpression, .caseInsensitive])
    }

    /// LRCLIB: exact match first (title, artist, album, length), then a search by title and artist, then by
    /// title alone, but only a song of the same length (within 3 s) so another song's words never show.
    private static func fetchLyrics(_ t: Track) async -> (lines: [LyricLine], synced: Bool)? {
        let title = cleanTitle(t.title)
        var hit = await lrclib("get", [.init(name: "track_name", value: t.title), .init(name: "artist_name", value: t.artist),
                                       .init(name: "album_name", value: t.album),
                                       .init(name: "duration", value: String(Int(t.duration)))]) as? [String: Any]
        if hit == nil || (hit?["syncedLyrics"] as? String) == nil {
            let results = await lrclib("search", [.init(name: "track_name", value: title),
                                                  .init(name: "artist_name", value: t.artist)]) as? [[String: Any]] ?? []
            hit = results.first { $0["syncedLyrics"] is String } ?? results.first ?? hit
        }
        if hit == nil, t.duration > 0 {
            let results = await lrclib("search", [.init(name: "q", value: title)]) as? [[String: Any]] ?? []
            let same = results.filter { abs(($0["duration"] as? Double ?? -99) - t.duration) <= 3 }
            hit = same.first { $0["syncedLyrics"] is String } ?? same.first
        }
        guard let hit else { return nil }
        return parse(["syncedLyrics": hit["syncedLyrics"] as? String, "plainLyrics": hit["plainLyrics"] as? String].compactMapValues { $0 })
    }

    private static func parse(_ raw: [String: String]) -> (lines: [LyricLine], synced: Bool)? {
        if let synced = raw["syncedLyrics"] {
            let lines = synced.split(separator: "\n").enumerated().compactMap { i, line -> LyricLine? in
                guard let m = line.firstMatch(of: /\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)/) else { return nil }
                let text = String(m.3).trimmingCharacters(in: .whitespaces)
                return LyricLine(id: i, time: (Double(m.1) ?? 0) * 60 + (Double(m.2) ?? 0), text: text.isEmpty ? "♪" : text)
            }
            if !lines.isEmpty { return (lines, true) }
        }
        if let plain = raw["plainLyrics"] {
            let lines = plain.split(separator: "\n").enumerated().map { LyricLine(id: $0.offset, time: 0, text: String($0.element)) }
            return lines.isEmpty ? nil : (lines, false)
        }
        return nil
    }

    private func clear() {
        track = nil
        playing = false
        artwork = nil
        artworkKey = ""
    }

    private func loadArtwork(_ t: Track, url: String?) {
        let key = "\(t.source.rawValue)|\(t.title)|\(t.album)"
        guard key != artworkKey else { return }
        artworkKey = key
        artwork = nil
        if t.source == .spotify, let url, let u = URL(string: url) {
            Task { [weak self] in
                guard let (data, _) = try? await URLSession.shared.data(from: u),
                      self?.artworkKey == key else { return }
                self?.artwork = NSImage(data: data)
            }
        } else if t.source == .music {
            run("tell application \"Music\" to return data of artwork 1 of current track") { [weak self] d in
                guard let self, self.artworkKey == key, let data = d?.data, !data.isEmpty else { return }
                self.artwork = NSImage(data: data)
            }
        }
    }

    /// AppleScript off the main thread (one serial queue), result back on main.
    private func run(_ source: String, then: @escaping @MainActor (NSAppleEventDescriptor?) -> Void) {
        queue.async {
            var error: NSDictionary?
            let result = NSAppleScript(source: source)?.executeAndReturnError(&error)
            if let error { NSLog("nowplaying: \(error)") }
            DispatchQueue.main.async { MainActor.assumeIsolated { then(result) } }
        }
    }
}
