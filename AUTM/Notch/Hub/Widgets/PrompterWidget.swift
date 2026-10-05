import SwiftUI

/// Teleprompter: big centered lines that scroll up past a reading line just under the camera.
/// Read words dim; what's next stays bright. Controls appear on hover (or while paused).
struct PrompterWidget: View {
    let store: PrompterStore
    let write: (String, Double) -> Void
    let canWrite: Bool
    @State private var hovering = false

    var body: some View {
        Group {
            if store.editing || store.isEmpty {
                PrompterEditor(store: store, write: write, canWrite: canWrite)
            } else {
                reader
            }
        }
        .onHover { hovering = $0 }
    }

    private var reader: some View {
        ZStack(alignment: .bottom) {
            PrompterScroll(store: store, controls: controls)
            if controls {
                PrompterControls(store: store)
                    .transition(.opacity.combined(with: .offset(y: 6)))
            }
        }
        .animation(.easeOut(duration: 0.18), value: hovering)
        .animation(.easeOut(duration: 0.18), value: store.mode)
    }

    private var controls: Bool { hovering || store.mode != .running }
}

// MARK: reading view

private struct PrompterScroll: View {
    let store: PrompterStore
    /// The control bar is over the bottom: fade the text out before it.
    let controls: Bool
    @State private var frames: [Int: CGRect] = [:]
    @State private var glide = Glide()
    /// The reading line sits this far down the view: close to the camera, with room above for context.
    private let eye: CGFloat = 0.3

    var body: some View {
        GeometryReader { g in
            TimelineView(.animation(paused: store.mode != .running)) { ctx in
                let pos = store.currentPosition(at: ctx.date)
                let current = line(at: pos)
                // voice moves `pos` in word-sized steps; the view eases toward it (no overshoot)
                let shown = store.mode == .running && !store.steady ? glide.toward(pos, at: ctx.date) : glide.set(pos)
                ZStack(alignment: .top) {
                    VStack(spacing: 10) {
                        ForEach(store.lines) { l in
                            LineText(line: l, read: pos - Double(l.first), size: store.fontSize,
                                     isCurrent: l.id == current?.id)
                                .padding(.top, l.paragraphStart && l.id > 0 ? store.fontSize * 0.5 : 0)
                                .background(GeometryReader { lg in
                                    Color.clear.preference(key: LineFrames.self, value: [l.id: lg.frame(in: .named("script"))])
                                })
                                .contentShape(Rectangle())
                                .onTapGesture { store.jump(to: l) }
                        }
                    }
                    .frame(maxWidth: 520)
                    .coordinateSpace(name: "script")
                    .offset(y: g.size.height * eye - scrollY(shown))
                }
                .frame(width: g.size.width, height: g.size.height, alignment: .top)
            }
        }
        .onPreferenceChange(LineFrames.self) { frames = $0 }
        .mask(
            LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.16),
                                   .init(color: .black, location: controls ? 0.56 : 0.7),
                                   .init(color: .clear, location: controls ? 0.8 : 1)],
                           startPoint: .top, endPoint: .bottom)
                .animation(.easeOut(duration: 0.18), value: controls)
        )
        .overlay(alignment: .topLeading) { eyeMark }
        .overlay(alignment: .bottom) {
            if store.finished {
                Text("The end")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Glass.muted)
                    .padding(.bottom, 44)
            }
        }
        .clipped()
    }

    /// A small emerald tick at the reading line.
    private var eyeMark: some View {
        GeometryReader { g in
            Capsule()
                .fill(Glass.accent)
                .frame(width: 3, height: store.fontSize * 0.9)
                .offset(x: 0, y: g.size.height * eye - store.fontSize * 0.45)
                .opacity(store.mode == .running ? 0.9 : 0.4)
        }
        .allowsHitTesting(false)
    }

    private func line(at pos: Double) -> PrompterStore.Line? {
        store.lines.last { Double($0.first) <= pos } ?? store.lines.first
    }

    /// Middle of a line's first row, inside the script.
    private func anchor(_ l: PrompterStore.Line) -> CGFloat? {
        guard let f = frames[l.id] else { return nil }
        let top = l.paragraphStart && l.id > 0 ? store.fontSize * 0.5 : 0
        return f.minY + top + min(f.height - top, store.fontSize * 1.25) / 2
    }

    /// The y of the reading point: from one line's anchor to the next as its words are read, so the
    /// script slides at an even pace with no jump between lines.
    private func scrollY(_ pos: Double) -> CGFloat {
        guard let current = line(at: pos), let a = anchor(current) else { return 0 }
        let through = min(1, max(0, (pos - Double(current.first)) / Double(max(1, current.words.count))))
        let next = store.lines.indices.contains(current.id + 1) ? anchor(store.lines[current.id + 1]) : nil
        let b = next ?? (frames[current.id].map { $0.maxY - store.fontSize * 0.6 } ?? a)
        return a + (b - a) * through
    }
}

/// Critically damped follow: eases toward the target and never passes it.
private final class Glide {
    private var shown: Double?
    private var last: Date?

    func set(_ value: Double) -> Double {
        shown = value
        last = nil
        return value
    }

    func toward(_ target: Double, at now: Date) -> Double {
        guard let s = shown, let t = last else {
            _ = set(target)
            last = now
            return target
        }
        last = now
        let dt = min(0.1, max(0, now.timeIntervalSince(t)))
        let next = target < s ? target : s + (target - s) * (1 - exp(-dt / 0.45))
        shown = next
        return next
    }
}

private struct LineFrames: PreferenceKey {
    static let defaultValue: [Int: CGRect] = [:]
    static func reduce(value: inout [Int: CGRect], nextValue: () -> [Int: CGRect]) {
        value.merge(nextValue()) { $1 }
    }
}

/// One line; words already read are dimmed, so you can see where Autm thinks you are.
private struct LineText: View {
    let line: PrompterStore.Line
    let read: Double                 // words of this line read (may be <0 or >count)
    let size: Double
    let isCurrent: Bool

    var body: some View {
        Text(attributed)
            .font(.system(size: size, weight: .semibold))
            .tracking(-0.4)
            .lineSpacing(size * 0.12)
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var attributed: AttributedString {
        let done = Int(read.rounded(.down))
        var out = AttributedString()
        for (i, w) in line.words.enumerated() {
            var part = AttributedString(i == 0 ? w : " " + w)
            part.foregroundColor = i < done ? Glass.faint : Glass.text
            out += part
        }
        return out
    }
}

// MARK: controls

private struct PrompterControls: View {
    let store: PrompterStore

    var body: some View {
        HStack(spacing: 2) {
            HubIconButton(symbol: store.mode == .running ? "pause.fill" : "play.fill", size: 12, filled: true) {
                store.toggle()
            }
            .help(store.mode == .running ? "Pause" : "Start")
            HubIconButton(symbol: "backward.end.fill", size: 11) { store.restart() }
                .help("From the top")
            divider
            HubIconButton(symbol: "minus", size: 10) { store.wpm -= 10 }
                .help("Slower")
            Text("\(Int(store.wpm))")
                .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(store.listening ? Glass.faint : Glass.text)
                .frame(minWidth: 28)
                .help(store.listening ? "Following your voice; this speed is used when you stop" : "Words a minute")
            HubIconButton(symbol: "plus", size: 10) { store.wpm += 10 }
                .help("Faster")
            divider
            HubIconButton(symbol: "textformat.size.smaller", size: 11) { store.fontSize -= 2 }
                .help("Smaller text")
            HubIconButton(symbol: "textformat.size.larger", size: 11) { store.fontSize += 2 }
                .help("Larger text")
            divider
            voiceToggle
            HubIconButton(symbol: "pencil", size: 11) {
                store.pause()
                store.editing = true
            }
            .help("Edit the script")
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 3)
        .background(Capsule().fill(.black.opacity(0.75)))
        .glassCard(radius: 16)
        .padding(.bottom, 2)
    }

    private var divider: some View {
        Rectangle().fill(Glass.hairline).frame(width: 1, height: 14).padding(.horizontal, 3)
    }

    private var voiceToggle: some View {
        Button { store.followVoice.toggle() } label: {
            HStack(spacing: 5) {
                Image(systemName: store.followVoice ? "waveform" : "waveform.slash")
                    .font(.system(size: 11, weight: .semibold))
                    .symbolEffect(.variableColor.iterative, isActive: store.listening && store.hearing)
                Text(store.voiceUnavailable && store.followVoice ? "No mic" : "Voice")
                    .font(.system(size: 11, weight: .semibold))
            }
            .foregroundStyle(store.followVoice && !store.voiceUnavailable ? Glass.accent : Glass.muted)
            .padding(.horizontal, 8)
            .frame(height: 24)
            .background(Capsule().fill(.white.opacity(store.followVoice ? 0.1 : 0.04)))
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help(store.followVoice ? "Scrolling follows your voice" : "Scrolling at a steady speed")
    }
}

// MARK: editing / writing

private struct PrompterEditor: View {
    let store: PrompterStore
    let write: (String, Double) -> Void
    let canWrite: Bool
    @State private var draft = ""
    @State private var topic = ""
    @State private var minutes: Double = 1

    var body: some View {
        VStack(spacing: 8) {
            ZStack(alignment: .topLeading) {
                TextEditor(text: $draft)
                    .font(.system(size: 13.5, weight: .medium))
                    .foregroundStyle(Glass.text)
                    .scrollContentBackground(.hidden)
                    .padding(8)
                if draft.isEmpty {
                    Text(store.writing ? "Autm is writing your script…" : "Paste your script, or have Autm write one below")
                        .font(.system(size: 13.5, weight: .medium))
                        .foregroundStyle(Glass.faint)
                        .padding(.horizontal, 13)
                        .padding(.vertical, 8)
                        .allowsHitTesting(false)
                }
            }
            .frame(maxHeight: .infinity)
            .glassCard(radius: 12)
            HStack(spacing: 8) {
                HubField(placeholder: canWrite ? "Write with Autm: what's it about?" : "Autm isn't connected",
                         symbol: "sparkles", text: $topic) { submit() }
                    .disabled(!canWrite || store.writing)
                Menu {
                    ForEach([0.5, 1, 2, 3, 5], id: \.self) { m in
                        Button(Self.length(m)) { minutes = m }
                    }
                } label: {
                    Text(Self.length(minutes))
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(Glass.text)
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .padding(.horizontal, 10)
                .frame(height: 32)
                .glassCard(radius: 10)
                if !store.isEmpty || !draft.isEmpty {
                    Button("Clear") {                                   // removes the script for good
                        draft = ""
                        store.load("")
                    }
                    .buttonStyle(.rich(.zinc, size: .small))
                }
                Button("Read") {
                    let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
                    if text != store.script { store.load(text) }          // empty text clears it too
                    store.editing = false
                }
                .buttonStyle(.rich(.emerald, size: .small))
                .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .onAppear { draft = store.script }
        .onChange(of: store.script) { _, new in draft = new }
    }

    private func submit() {
        let t = topic.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        store.writing = true
        write(t, minutes)
        topic = ""
    }

    static func length(_ m: Double) -> String { m < 1 ? "30 sec" : "\(Int(m)) min" }
}
