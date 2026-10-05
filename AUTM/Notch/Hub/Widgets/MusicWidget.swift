import SwiftUI

/// Now Playing: the player on the left (artwork, track, scrubber, controls), the song's synced
/// lyrics on the right; with no lyrics, or nothing playing, the players you have, to jump into.
struct MusicWidget: View {
    let store: NowPlayingStore
    let settings: HubSettings
    var output: AudioOutputStore? = nil
    @State private var panel: Panel = .lyrics
    /// The lyrics panel: on by default when the song has lyrics, or when you asked for it.
    @State private var showLyrics = true

    enum Panel { case lyrics, queue, output }

    var body: some View {
        if let t = store.track {
            let accent = settings.artworkTint ? store.accent : .white
            HStack(alignment: .center, spacing: 22) {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .center, spacing: 14) {
                        BadgedArtwork(store: store, size: 86)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(t.title.isEmpty ? "Unknown" : t.title)
                                .font(.system(size: 16, weight: .bold))
                                .tracking(-0.3)
                                .foregroundStyle(.white)
                                .lineLimit(2)
                            Text([t.artist, t.album == t.title ? "" : t.album].filter { !$0.isEmpty }
                                    .joined(separator: " · "))
                                .font(.system(size: 12, weight: .medium))
                                .foregroundStyle(.white.opacity(0.55))
                                .lineLimit(1)
                            Equalizer(paused: !store.playing, tint: accent)
                                .opacity(store.playing ? 1 : 0.3)
                                .padding(.top, 4)
                        }
                    }
                    Scrubber(store: store, duration: t.duration, tint: accent)
                    // queue · favourite | back · play · forward | shuffle · repeat · output
                    HStack(spacing: 0) {
                        Toggled(symbol: "list.bullet", on: panel == .queue, tint: accent) { flip(.queue) }
                            .help("Playing Next")
                        Toggled(symbol: "quote.bubble", on: panel == .lyrics && showLyrics, tint: accent) {
                            if panel == .lyrics && sidePanel { showLyrics = false; askedForLyrics = false }
                            else { panel = .lyrics; showLyrics = true; askedForLyrics = true }
                        }
                        .help("Lyrics")
                        if store.canFavorite {
                            Toggled(symbol: store.favorited ? "star.fill" : "star", on: store.favorited, tint: accent) {
                                store.toggleFavorite()
                            }
                            .help(store.favorited ? "Remove from Favourites" : "Favourite")
                        }
                        Spacer(minLength: 4)
                        HubIconButton(symbol: "backward.fill", size: 15, tint: .white) { store.previous() }
                        Spacer(minLength: 4)
                        PlayButton(store: store, size: 40, tint: accent)
                        Spacer(minLength: 4)
                        HubIconButton(symbol: "forward.fill", size: 15, tint: .white) { store.next() }
                        Spacer(minLength: 4)
                        Toggled(symbol: "shuffle", on: store.shuffle, tint: accent) { store.toggleShuffle() }
                        Toggled(symbol: "repeat", on: store.looping, tint: accent) { store.toggleRepeat() }
                        if output != nil {
                            Toggled(symbol: "airplayaudio", on: panel == .output, tint: accent) { flip(.output) }
                                .help("Play on…")
                        }
                    }
                }
                .frame(maxWidth: sidePanel ? 300 : .infinity)
                if sidePanel {
                    Group {
                        switch panel {
                        case .queue: QueuePanel(store: store, tint: accent)
                        case .output: if let output { OutputPanel(store: output, tint: accent) }
                        case .lyrics:
                            if !store.lyrics.isEmpty {
                                LyricsPanel(store: store, tint: accent)
                            } else {
                                NoLyrics(store: store, tint: accent)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    .transition(.opacity.combined(with: .move(edge: .trailing)))
                    .id(panel)
                }
            }
            .frame(maxHeight: .infinity)
            .animation(.easeInOut(duration: 0.5), value: store.palette)
            .animation(Theme.textSwap, value: store.track)
            .animation(.spring(response: 0.32, dampingFraction: 0.85), value: panel)
        } else {
            JumpIn(title: "Nothing playing")
        }
    }

    /// Lyrics, Up Next or outputs beside the player; with none of them the player spreads out.
    private var sidePanel: Bool {
        panel != .lyrics || (showLyrics && (!store.lyrics.isEmpty || askedForLyrics))
    }
    /// You pressed Lyrics for a song that has none found: show why, and other versions.
    @State private var askedForLyrics = false

    private func flip(_ p: Panel) {
        panel = panel == p ? .lyrics : p
        if panel == .queue { store.loadQueue() }
        if panel == .output { output?.refresh() }
    }
}

/// No lyrics matched this song: say so, and offer other versions with the same title to pick from.
private struct NoLyrics: View {
    let store: NowPlayingStore
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("LYRICS").font(.system(size: 10, weight: .bold)).tracking(0.8).foregroundStyle(Glass.faint)
            if store.lyricsLoading {
                HStack(spacing: 8) { ProgressView().controlSize(.small); Text("Looking for lyrics…") }
                    .font(.system(size: 12.5, weight: .medium)).foregroundStyle(Glass.muted)
            } else {
                Text("No lyrics for this version yet")
                    .font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                Text(store.lyricCandidates.isEmpty ? "LRCLIB doesn't have this recording." : "Same title, other versions. Pick one:")
                    .font(.system(size: 11.5, weight: .medium)).foregroundStyle(Glass.muted)
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(store.lyricCandidates) { c in
                            Button { store.useLyrics(c) } label: {
                                HStack(spacing: 8) {
                                    Image(systemName: c.synced ? "text.line.first.and.arrowtriangle.forward" : "text.alignleft")
                                        .font(.system(size: 11, weight: .semibold)).foregroundStyle(tint).frame(width: 18)
                                    VStack(alignment: .leading, spacing: 0) {
                                        Text(c.title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                                        Text("\(c.artist) · \(Int(c.duration) / 60):\(String(format: "%02d", Int(c.duration) % 60))\(c.synced ? " · synced" : "")")
                                            .font(.system(size: 10.5)).foregroundStyle(Glass.muted).lineLimit(1)
                                    }
                                    Spacer(minLength: 0)
                                }
                                .padding(.horizontal, 8).frame(height: 34)
                                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(.white.opacity(0.06)))
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(PressableStyle())
                        }
                    }
                }
            }
        }
        .onAppear { if store.lyricCandidates.isEmpty { store.searchLyricVersions() } }
    }
}

/// Playing Next: the rest of the playlist; click one to play it now.
private struct QueuePanel: View {
    let store: NowPlayingStore
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("PLAYING NEXT")
                .font(.system(size: 10, weight: .bold)).tracking(0.8).foregroundStyle(Glass.faint)
            if !store.hasQueue {
                Text("Spotify doesn't share its queue with other apps. Music's Up Next shows here.")
                    .font(.system(size: 12, weight: .medium)).foregroundStyle(Glass.muted)
            } else if store.upNext.isEmpty {
                Text("Nothing after this song").font(.system(size: 12, weight: .medium)).foregroundStyle(Glass.muted)
            }
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(store.upNext) { item in
                        Button { store.play(item) } label: {
                            HStack(spacing: 10) {
                                Image(systemName: "music.note")
                                    .font(.system(size: 12, weight: .semibold)).foregroundStyle(tint)
                                    .frame(width: 30, height: 30)
                                    .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(.white.opacity(0.08)))
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(item.title).font(.system(size: 12.5, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                                    Text(item.artist).font(.system(size: 11, weight: .medium)).foregroundStyle(Glass.muted).lineLimit(1)
                                }
                                Spacer(minLength: 0)
                                Image(systemName: "play.fill").font(.system(size: 9)).foregroundStyle(Glass.faint)
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(PressableStyle())
                        .help("Play now")
                    }
                }
            }
        }
    }
}

/// Where the sound plays: this Mac's outputs, and Music's AirPlay speakers with their own volume.
private struct OutputPanel: View {
    let store: AudioOutputStore
    let tint: Color

    var body: some View {
        ScrollView(.vertical, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 5) {
                Text("PLAY ON")
                    .font(.system(size: 10, weight: .bold)).tracking(0.8).foregroundStyle(Glass.faint)
                ForEach(store.devices) { d in
                    Button { store.select(d) } label: {
                        HStack(spacing: 10) {
                            Image(systemName: d.symbol).font(.system(size: 13, weight: .semibold)).frame(width: 22)
                            Text(d.name).font(.system(size: 12.5, weight: .semibold)).lineLimit(1)
                            Spacer(minLength: 0)
                            if d.id == store.current {
                                Image(systemName: "checkmark").font(.system(size: 11, weight: .bold)).foregroundStyle(tint)
                            }
                        }
                        .foregroundStyle(.white)
                        .padding(.horizontal, 10).frame(height: 30)
                        .background(RoundedRectangle(cornerRadius: 9, style: .continuous)
                            .fill(.white.opacity(d.id == store.current ? 0.12 : 0.05)))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(PressableStyle())
                }
                if !store.speakers.isEmpty {
                    Text("AIRPLAY (MUSIC)")
                        .font(.system(size: 10, weight: .bold)).tracking(0.8).foregroundStyle(Glass.faint)
                        .padding(.top, 6)
                    ForEach(store.speakers) { sp in
                        HStack(spacing: 8) {
                            Button { store.toggle(sp) } label: {
                                HStack(spacing: 8) {
                                    Image(systemName: sp.selected ? "checkmark.circle.fill" : "circle")
                                        .foregroundStyle(sp.selected ? tint : Glass.faint)
                                    Text(sp.name).font(.system(size: 12.5, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                                }
                            }
                            .buttonStyle(.plain)
                            Spacer(minLength: 0)
                            if sp.selected {
                                CircleButton(symbol: "minus", size: 24) { store.nudge(sp, by: -10) }
                                Text("\(sp.volume)").font(.system(size: 11, weight: .bold).monospacedDigit())
                                    .foregroundStyle(Glass.muted).frame(width: 24)
                                CircleButton(symbol: "plus", size: 24) { store.nudge(sp, by: 10) }
                            }
                        }
                        .padding(.horizontal, 10).frame(height: 32)
                        .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(.white.opacity(0.05)))
                    }
                }
            }
        }
    }
}

/// The line being sung, large; the one before it and the next two, quiet. Plain lyrics scroll.
private struct LyricsPanel: View {
    let store: NowPlayingStore
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("LYRICS")
                .font(.system(size: 10, weight: .bold))
                .tracking(0.8)
                .foregroundStyle(Glass.faint)
            if store.lyricsSynced {
                TimelineView(.periodic(from: .now, by: 0.25)) { ctx in
                    let i = store.lyricIndex(at: store.position(at: ctx.date)) ?? -1
                    VStack(alignment: .leading, spacing: 7) {
                        line(i - 1, size: 13, opacity: 0.3)
                        line(i, size: 17, opacity: 1, current: true)
                        line(i + 1, size: 14, opacity: 0.45)
                        line(i + 2, size: 14, opacity: 0.25)
                    }
                    .animation(.easeInOut(duration: 0.35), value: i)
                }
            } else {
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(store.lyrics) { l in
                            Text(l.text).font(.system(size: 13, weight: .semibold)).foregroundStyle(.white.opacity(0.6))
                        }
                    }
                }
            }
        }
    }

    @ViewBuilder private func line(_ i: Int, size: CGFloat, opacity: Double, current: Bool = false) -> some View {
        let text = i >= 0 && i < store.lyrics.count ? store.lyrics[i].text : (current && i < 0 ? "♪" : " ")
        Text(text)
            .font(.system(size: size, weight: current ? .bold : .semibold))
            .tracking(current ? -0.3 : 0)
            .foregroundStyle(current ? .white : .white.opacity(opacity))
            .lineLimit(2)
            .shadow(color: current ? tint.opacity(0.35) : .clear, radius: 8)
            .id(i)
            .transition(.opacity.combined(with: .move(edge: .bottom)))
    }
}

/// The music and video players installed on this Mac; click one to open it.
private struct JumpIn: View {
    var title: String? = nil

    private static let players: [(String, String)] = [
        ("com.spotify.client", "Spotify"), ("com.apple.Music", "Music"), ("com.apple.podcasts", "Podcasts"),
        ("com.tidal.desktop", "TIDAL"), ("com.deezer.deezer-desktop", "Deezer"), ("com.amazon.music", "Amazon Music"),
        ("com.apple.TV", "TV"), ("org.videolan.vlc", "VLC"), ("com.colliderli.iina", "IINA"),
    ]

    var body: some View {
        let installed = Self.players.compactMap { bid, name -> (String, NSImage)? in
            guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bid) else { return nil }
            return (name, NSWorkspace.shared.icon(forFile: url.path))
        }
        VStack(alignment: title == nil ? .leading : .center, spacing: 10) {
            VStack(alignment: title == nil ? .leading : .center, spacing: 2) {
                Text(title ?? "JUMP IN")
                    .font(title == nil ? .system(size: 10, weight: .bold) : .system(size: 15, weight: .semibold))
                    .tracking(title == nil ? 0.8 : 0)
                    .foregroundStyle(title == nil ? Glass.faint : Glass.text)
                Text("Open a player")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Glass.muted)
            }
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(56), spacing: 10), count: min(max(installed.count, 1), 5)),
                      spacing: 10) {
                ForEach(installed, id: \.0) { name, icon in
                    Button {
                        if let bid = Self.players.first(where: { $0.1 == name })?.0,
                           let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bid) {
                            NSWorkspace.shared.openApplication(at: url, configuration: .init())
                        }
                    } label: {
                        VStack(spacing: 4) {
                            Image(nsImage: icon).resizable().frame(width: 36, height: 36)
                            Text(name).font(.system(size: 10, weight: .medium)).foregroundStyle(Glass.muted).lineLimit(1)
                        }
                        .frame(width: 56)
                    }
                    .buttonStyle(.plain)
                    .help("Open \(name)")
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: title == nil ? .topLeading : .center)
    }
}

/// Artwork with the player app's icon on its bottom-right corner.
struct BadgedArtwork: View {
    let store: NowPlayingStore
    let size: CGFloat

    var body: some View {
        Artwork(image: store.artwork, size: size)
            .overlay(alignment: .bottomTrailing) {
                if let icon = store.appIcon {
                    // the player's logo as a round badge sitting on the artwork's corner
                    let d = max(22, size * 0.3)
                    Image(nsImage: icon)
                        .resizable()
                        .scaledToFill()
                        .scaleEffect(1.18)                 // trims the icon's own rounded-square margin
                        .frame(width: d, height: d)
                        .clipShape(Circle())
                        .overlay(Circle().strokeBorder(.black.opacity(0.55), lineWidth: 2))
                        .shadow(color: .black.opacity(0.5), radius: 5, y: 2)
                        .offset(x: d * 0.22, y: d * 0.22)
                        .help(store.track?.source.name ?? "")
                }
            }
    }
}

private struct PlayButton: View {
    let store: NowPlayingStore
    let size: CGFloat
    let tint: Color
    @State private var hovering = false

    var body: some View {
        Button { store.playPause() } label: {
            Image(systemName: store.playing ? "pause.fill" : "play.fill")
                .font(.system(size: size * 0.4, weight: .bold))
                .foregroundStyle(.black.opacity(0.85))
                .offset(x: store.playing ? 0 : size * 0.03)
                .frame(width: size, height: size)
                .background(Circle().fill(tint))
                .shadow(color: tint.opacity(0.45), radius: hovering ? 12 : 7)
                .scaleEffect(hovering ? 1.05 : 1)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.spring(response: 0.25, dampingFraction: 0.7), value: hovering)
    }
}

/// Shuffle / repeat: tinted with a dot underneath when on.
private struct Toggled: View {
    let symbol: String
    let on: Bool
    let tint: Color
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: 3) {
                Image(systemName: symbol).font(.system(size: 12.5, weight: .bold))
                Circle().fill(on ? tint : .clear).frame(width: 3.5, height: 3.5)
            }
            .foregroundStyle(on ? tint : .white.opacity(0.45))
            .frame(width: 26, height: 30)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(symbol == "shuffle" ? "Shuffle" : "Repeat")
    }
}

struct Artwork: View {
    let image: NSImage?
    let size: CGFloat

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: size * 0.16, style: .continuous)
        ZStack {
            if let image {
                Image(nsImage: image).resizable().scaledToFill()
            } else {
                shape.fill(LinearGradient(colors: [.white.opacity(0.12), .white.opacity(0.04)],
                                          startPoint: .top, endPoint: .bottom))
                Image(systemName: "music.note")
                    .font(.system(size: size * 0.3, weight: .medium))
                    .foregroundStyle(Glass.faint)
            }
        }
        .frame(width: size, height: size)
        .clipShape(shape)
        .overlay(shape.strokeBorder(.white.opacity(0.12), lineWidth: 1))
        .shadow(color: .black.opacity(0.45), radius: 10, y: 5)
    }
}

private struct Scrubber: View {
    let store: NowPlayingStore
    let duration: TimeInterval
    var tint: Color = .white
    var inline = false              // times on either side of the bar, one line
    @State private var dragging: Double?

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { ctx in
            let pos = dragging ?? store.position(at: ctx.date)
            if inline {
                HStack(spacing: 10) {
                    label(Self.time(pos))
                    bar(pos)
                    label("-" + Self.time(max(0, duration - pos)))
                }
            } else {
                VStack(spacing: 4) {
                    bar(pos)
                    HStack {
                        label(Self.time(pos))
                        Spacer()
                        label("-" + Self.time(max(0, duration - pos)))
                    }
                }
            }
        }
    }

    private func label(_ s: String) -> some View {
        Text(s)
            .font(.system(size: 10.5, weight: .medium).monospacedDigit())
            .foregroundStyle(.white.opacity(0.5))
    }

    private func bar(_ pos: Double) -> some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(.white.opacity(0.15))
                Capsule().fill(tint)
                    .frame(width: duration > 0 ? g.size.width * pos / duration : 0)
                    .shadow(color: tint.opacity(0.5), radius: 4)
            }
            .frame(height: dragging == nil ? 4 : 6)
            .frame(maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0)
                .onChanged { v in dragging = min(max(v.location.x / g.size.width, 0), 1) * duration }
                .onEnded { _ in
                    if let d = dragging { store.seek(to: d) }
                    dragging = nil
                })
        }
        .frame(height: 12)
        .animation(.easeOut(duration: 0.15), value: dragging == nil)
    }

    static func time(_ s: TimeInterval) -> String {
        let s = Int(s)
        return String(format: "%d:%02d", s / 60, s % 60)
    }
}
