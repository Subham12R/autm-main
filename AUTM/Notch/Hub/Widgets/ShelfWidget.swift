import AppKit
import QuickLookThumbnailing
import SwiftUI
import UniformTypeIdentifiers

/// Shelf: drop anything on the notch to keep it here, drag it back out into any app. While a file is
/// being dragged over the notch, the shelf turns into four drop zones: Keep, AirDrop, Zip, Convert.
/// Select files to zip, convert, share or remove them together.
struct ShelfWidget: View {
    let shelf: ShelfStore
    let state: NotchState
    var actions: ShelfActions? = nil
    @State private var selecting = false
    @State private var selected = Set<ShelfStore.Item.ID>()

    var body: some View {
        ZStack {
            if state.fileDrag, let actions {
                DropZones(shelf: shelf, actions: actions, done: { state.closeAfterDrop() }, choose: { urls in
                    actions.choosing = urls                 // stay open on the format picker
                    state.choosingFormat = true
                    state.fileDrag = false
                })
                .transition(.opacity.combined(with: .scale(scale: 0.97)))
            } else if let actions, let urls = actions.choosing {
                ConvertPicker(urls: urls, close: {
                    actions.choosing = nil
                    state.choosingFormat = false
                }, pick: { format in
                    actions.choosing = nil
                    state.choosingFormat = false
                    state.closeAfterDrop()                  // the closed notch shows the progress
                    actions.convert(urls, to: format)
                })
                .transition(.opacity.combined(with: .scale(scale: 0.97)))
            } else {
                content
                    .transition(.opacity)
            }
        }
        .overlay(alignment: .top) {
            if let job = actions?.job {
                JobChip(job: job) { actions?.cancel() }
                    .transition(.move(edge: .top).combined(with: .opacity))
            } else if let message = actions?.lastDone ?? actions?.lastError {
                Label(message, systemImage: actions?.lastDone != nil ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 12).frame(height: 28)
                    .background(Capsule().fill(Color(white: 0.14)))
                    .overlay(Capsule().strokeBorder(.white.opacity(0.12), lineWidth: 1))
                    .shadow(color: .black.opacity(0.4), radius: 8, y: 3)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: actions?.lastDone)
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: actions?.job == nil)
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: state.fileDrag)
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: actions?.choosing)
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: actions?.job)
        .onChange(of: shelf.items.map(\.id)) { _, ids in selected.formIntersection(ids) }
    }

    // MARK: Content

    private var content: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            if shelf.items.isEmpty {
                emptyState
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) {
                        ForEach(shelf.items) { item in
                            ShelfTile(item: item, shelf: shelf, selecting: selecting, selected: selected.contains(item.id)) {
                                toggle(item)
                            }
                            .transition(.scale(scale: 0.8).combined(with: .opacity))
                        }
                    }
                    .padding(.horizontal, 2)
                    .padding(.vertical, 4)
                    .animation(.spring(response: 0.35, dampingFraction: 0.8), value: shelf.items.map(\.id))
                }
                .frame(maxHeight: .infinity, alignment: .top)
                .overlay(alignment: .bottom) {
                    if selecting && !selected.isEmpty, let actions {
                        ActionBar(urls: chosen.compactMap(\.url), count: selected.count, actions: actions) {
                            for id in selected { shelf.remove(id) }
                            selected = []
                        }
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                }
                .animation(.spring(response: 0.3, dampingFraction: 0.85), value: selected.isEmpty)
            }
        }
        // a drop on the shelf itself keeps it (drags from other apps are handled by the zones)
        .onDrop(of: [.fileURL, .url, .image, .plainText], isTargeted: nil) { shelf.add($0); return true }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Text(shelf.items.isEmpty ? "Nothing here yet" : "\(shelf.items.count) item\(shelf.items.count == 1 ? "" : "s")")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Glass.muted)
            Spacer()
            if !shelf.items.isEmpty {
                if selecting {
                    Pill(title: selected.count == shelf.items.count ? "None" : "All") {
                        selected = selected.count == shelf.items.count ? [] : Set(shelf.items.map(\.id))
                    }
                }
                Pill(title: selecting ? "Done" : "Select", filled: selecting) {
                    selecting.toggle()
                    if !selecting { selected = [] }
                }
                Pill(title: "Clear") { shelf.clear(); selected = [] }
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: 10) {
            Image(systemName: "tray.and.arrow.down.fill")
                .font(.system(size: 30, weight: .medium))
                .foregroundStyle(.white.opacity(0.5))
            Text("Drop files here")
                .font(.system(size: 16, weight: .bold))
                .foregroundStyle(.white.opacity(0.85))
            Text("Or drag anything onto the notch. Jiggle a drag anywhere for the Basket.")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Glass.muted)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous)
            .strokeBorder(.white.opacity(0.14), style: StrokeStyle(lineWidth: 1.5, dash: [7, 6])))
    }

    private var chosen: [ShelfStore.Item] { shelf.items.filter { selected.contains($0.id) } }

    private func toggle(_ item: ShelfStore.Item) {
        if selected.contains(item.id) { selected.remove(item.id) } else { selected.insert(item.id) }
    }
}

private struct Pill: View {
    let title: String
    var filled = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(filled ? .black : .white.opacity(0.85))
                .padding(.horizontal, 11).frame(height: 24)
                .background(Capsule().fill(filled ? Color.white : .white.opacity(0.1)))
        }
        .buttonStyle(PressableStyle())
    }
}

// MARK: Tile

/// One thing on the shelf: a real preview (Quick Look), its name and size. Drag it out to use it.
private struct ShelfTile: View {
    let item: ShelfStore.Item
    let shelf: ShelfStore
    let selecting: Bool
    let selected: Bool
    let toggle: () -> Void
    @State private var hovering = false
    @State private var thumb: NSImage?

    private static let blue = Color(red: 0.2, green: 0.5, blue: 1.0)

    var body: some View {
        VStack(spacing: 6) {
            preview
                .frame(width: 78, height: 78)
                .overlay(alignment: .bottomTrailing) {
                    if selecting {
                        Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                            .font(.system(size: 17, weight: .semibold))
                            .foregroundStyle(.white, selected ? Self.blue : .black.opacity(0.35))
                            .shadow(color: .black.opacity(0.4), radius: 2)
                            .offset(x: 4, y: 4)
                            .transition(.scale.combined(with: .opacity))
                    }
                }
            Text(item.title)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.white.opacity(0.9))
                .lineLimit(1)
                .truncationMode(.middle)
                .frame(width: 92)
            Text(detail)
                .font(.system(size: 9.5, weight: .medium))
                .foregroundStyle(Glass.faint)
                .lineLimit(1)
        }
        .padding(.horizontal, 6).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous)
            .fill(.white.opacity(selected ? 0.14 : hovering ? 0.08 : 0.0)))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous)
            .strokeBorder(selected ? Self.blue.opacity(0.9) : .clear, lineWidth: 1.5))
        .overlay(alignment: .topTrailing) {
            if hovering && !selecting {
                Button { shelf.remove(item.id) } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 8.5, weight: .heavy))
                        .foregroundStyle(.white)
                        .frame(width: 18, height: 18)
                        .background(Circle().fill(Color(white: 0.25)))
                        .overlay(Circle().strokeBorder(.white.opacity(0.2), lineWidth: 0.5))
                }
                .buttonStyle(PressableStyle())
                .offset(x: 3, y: -3)
                .help("Remove from the shelf")
                .transition(.scale.combined(with: .opacity))
            }
        }
        .scaleEffect(hovering && !selecting ? 1.04 : 1)
        .animation(.spring(response: 0.25, dampingFraction: 0.7), value: hovering)
        .animation(.spring(response: 0.25, dampingFraction: 0.7), value: selected)
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .onTapGesture(count: 2) { shelf.open(item) }
        .onTapGesture { if selecting { toggle() } }
        .onDrag { shelf.provider(for: item) }
        .help(item.kind == .file ? "Drag it into any app; double-click to open" : item.value)
        .contextMenu {
            Button("Open") { shelf.open(item) }
            Button("Copy") { shelf.copy(item) }
            if item.kind == .file { Button("Show in Finder") { shelf.reveal(item) } }
            Button("AirDrop") { shelf.airDrop(item) }
            Divider()
            Button("Remove", role: .destructive) { shelf.remove(item.id) }
        }
        .task(id: item.id) { thumb = await Self.thumbnail(item) }
    }

    @ViewBuilder private var preview: some View {
        switch item.kind {
        case .file:
            if let thumb {
                Image(nsImage: thumb).resizable().scaledToFit()
                    .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .shadow(color: .black.opacity(0.35), radius: 4, y: 2)
            } else {
                Image(nsImage: NSWorkspace.shared.icon(forFile: item.value)).resizable().scaledToFit()
            }
        case .link:
            symbolTile("link", tint: Color(red: 0.35, green: 0.6, blue: 1.0))
        case .text:
            Text(item.value)
                .font(.system(size: 8, weight: .medium))
                .foregroundStyle(.black.opacity(0.75))
                .lineLimit(7)
                .padding(7)
                .frame(width: 62, height: 74, alignment: .topLeading)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color(white: 0.95)))
                .shadow(color: .black.opacity(0.35), radius: 4, y: 2)
        }
    }

    private func symbolTile(_ symbol: String, tint: Color) -> some View {
        Image(systemName: symbol)
            .font(.system(size: 24, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: 64, height: 64)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(LinearGradient(colors: [tint, tint.blend(.black, 0.35)], startPoint: .top, endPoint: .bottom)))
    }

    private var detail: String {
        switch item.kind {
        case .link: return "Link"
        case .text: return "Text"
        case .file:
            let url = URL(fileURLWithPath: item.value)
            let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize).map {
                ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file)
            }
            let kind = url.pathExtension.uppercased()
            return [kind.isEmpty ? nil : kind, size].compactMap { $0 }.joined(separator: " · ")
        }
    }

    /// Quick Look's own preview of the file (the first page of a PDF, a frame of a video), else nil.
    private static func thumbnail(_ item: ShelfStore.Item) async -> NSImage? {
        guard item.kind == .file else { return nil }
        let req = QLThumbnailGenerator.Request(fileAt: URL(fileURLWithPath: item.value), size: CGSize(width: 156, height: 156),
                                               scale: 2, representationTypes: .thumbnail)
        return try? await QLThumbnailGenerator.shared.generateBestRepresentation(for: req).nsImage
    }
}

// MARK: Selection actions

/// What to do with the selected files, floating over the bottom of the shelf.
private struct ActionBar: View {
    let urls: [URL]
    let count: Int
    let actions: ShelfActions
    let remove: () -> Void

    var body: some View {
        let formats = ShelfActions.formats(for: urls)
        HStack(spacing: 4) {
            Text("\(count) selected")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(.white.opacity(0.7))
                .padding(.horizontal, 8)
            divider
            button("doc.zipper", "Zip") { actions.zip(urls) }.disabled(urls.isEmpty)
            if !formats.isEmpty {
                Menu {
                    ForEach(formats) { f in Button("To \(f.rawValue)") { actions.convert(urls, to: f) } }
                } label: {
                    Label("Convert", systemImage: "arrow.triangle.2.circlepath")
                        .font(.system(size: 11.5, weight: .semibold))
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .padding(.horizontal, 8)
            }
            button("dot.radiowaves.left.and.right", "AirDrop") {
                ShelfStore.airDrop(urls)
            }
            .disabled(urls.isEmpty)
            button("folder", "Show") { NSWorkspace.shared.activateFileViewerSelecting(urls) }.disabled(urls.isEmpty)
            divider
            button("trash", "", tint: Glass.rose, action: remove).help("Remove from the shelf")
        }
        .padding(.horizontal, 6)
        .frame(height: 36)
        .background(Capsule().fill(Color(white: 0.12)))
        .overlay(Capsule().strokeBorder(.white.opacity(0.12), lineWidth: 1))
        .shadow(color: .black.opacity(0.45), radius: 12, y: 5)
        .padding(.bottom, 2)
    }

    private var divider: some View { Rectangle().fill(.white.opacity(0.12)).frame(width: 1, height: 16) }

    private func button(_ symbol: String, _ title: String, tint: Color = .white, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: symbol).font(.system(size: 11.5, weight: .semibold))
                if !title.isEmpty { Text(title).font(.system(size: 11.5, weight: .semibold)) }
            }
            .foregroundStyle(tint)
            .padding(.horizontal, 8).frame(height: 28)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressableStyle())
    }
}

// MARK: Drop zones

/// While a file is dragged over the notch: Keep, AirDrop, Zip, Convert. The one under the pointer
/// lights up; letting go there does it.
private struct DropZones: View {
    let shelf: ShelfStore
    let actions: ShelfActions
    /// A drop landed: put the zones away (the drag is over).
    let done: () -> Void
    /// Dropped on Convert: show the formats to pick from.
    let choose: ([URL]) -> Void

    var body: some View {
        HStack(spacing: 10) {
            Zone(symbol: "tray.and.arrow.down.fill", title: "Keep", detail: "On the shelf") { providers in
                shelf.add(providers)
                done()
                ActivityCenter.shared.show(ActivityBanner(symbol: "tray.and.arrow.down.fill", tint: .blue,
                                                          title: providers.count == 1 ? "On the Shelf" : "\(providers.count) things on the Shelf",
                                                          subtitle: "Drag it out whenever you need it", seconds: 2.5))
            }
            Zone(symbol: "dot.radiowaves.left.and.right", title: "AirDrop", detail: "To a nearby device") { providers in
                done()
                Self.urls(providers) { ShelfStore.airDrop($0) }
            }
            Zone(symbol: "doc.zipper", title: "Zip", detail: "Next to the original") { providers in
                done()
                Self.urls(providers) { actions.zip($0) }
            }
            Zone(symbol: "arrow.triangle.2.circlepath", title: "Convert", detail: "Pick a format: PNG, JPEG, WebP…") { providers in
                Self.urls(providers) { urls in
                    if ShelfActions.formats(for: urls).isEmpty {     // nothing to convert it to: keep it instead
                        done()
                        shelf.add(providers)
                        ActivityCenter.shared.show(ActivityBanner(symbol: "tray.and.arrow.down.fill", tint: .blue,
                                                                  title: "Can't convert that", subtitle: "Kept it on the Shelf", seconds: 2.5))
                    } else {
                        choose(urls)
                    }
                }
            }
        }
    }

    /// The files in a drop, delivered on the main actor: temporary ones (a screenshot's floating thumbnail)
    /// copied somewhere they'll stay, and images without a file saved as PNGs. Nothing usable: a short
    /// banner says so instead of silently doing nothing.
    static func urls(_ providers: [NSItemProvider], then: @escaping @MainActor ([URL]) -> Void) {
        var found: [URL] = []
        let group = DispatchGroup()
        for p in providers {
            if p.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
                group.enter()
                _ = p.loadObject(ofClass: URL.self) { url, _ in
                    let kept = url.map { ShelfStore.stable($0) }        // copy now, before the drag's temp file goes
                    DispatchQueue.main.async {
                        if let kept { found.append(kept) }
                        group.leave()
                    }
                }
            } else if p.canLoadObject(ofClass: NSImage.self) {
                group.enter()
                _ = p.loadObject(ofClass: NSImage.self) { image, _ in
                    DispatchQueue.main.async {
                        if let image = image as? NSImage, let url = MainActor.assumeIsolated({ ShelfStore.save(image) }) { found.append(url) }
                        group.leave()
                    }
                }
            }
        }
        group.notify(queue: .main) {
            MainActor.assumeIsolated {
                if found.isEmpty {
                    ActivityCenter.shared.show(ActivityBanner(symbol: "questionmark.circle", tint: .white, title: "No file in that drop",
                                                              subtitle: "Drop a file or an image", seconds: 2.5))
                } else {
                    then(found)
                }
            }
        }
    }

    private struct Zone: View {
        let symbol: String
        let title: String
        let detail: String
        let drop: ([NSItemProvider]) -> Void
        @State private var over = false

        var body: some View {
            VStack(spacing: 7) {
                Image(systemName: symbol)
                    .font(.system(size: 24, weight: .semibold))
                    .symbolEffect(.bounce, value: over)
                Text(title).font(.system(size: 14, weight: .bold))
                Text(detail).font(.system(size: 10, weight: .medium)).foregroundStyle(.white.opacity(0.5))
                    .multilineTextAlignment(.center)
            }
            .foregroundStyle(.white.opacity(over ? 1 : 0.8))
            .padding(.horizontal, 6)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(.white.opacity(over ? 0.17 : 0.06)))
            .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous)
                .strokeBorder(.white.opacity(over ? 0.45 : 0.1), lineWidth: over ? 1.5 : 1))
            .scaleEffect(over ? 1.04 : 1)
            .animation(.spring(response: 0.25, dampingFraction: 0.7), value: over)
            .onDrop(of: [.fileURL, .url, .image, .plainText], isTargeted: $over) { providers in
                drop(providers)
                return true
            }
        }
    }
}

/// Dropped on Convert, Droppy style: the file (thumbnail, name, size) and a button per format; ✕ puts it away.
private struct ConvertPicker: View {
    let urls: [URL]
    let close: () -> Void
    let pick: (ShelfActions.Format) -> Void
    @State private var thumb: NSImage?

    private var formats: [ShelfActions.Format] { ShelfActions.formats(for: urls) }

    private var size: String {
        let bytes = urls.reduce(Int64(0)) { $0 + Int64((try? $1.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0) }
        return ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    var body: some View {
        VStack(spacing: 14) {
            HStack(spacing: 14) {
                Group {
                    if let thumb { Image(nsImage: thumb).resizable().scaledToFill() }
                    else { Image(nsImage: NSWorkspace.shared.icon(forFile: urls[0].path)).resizable().scaledToFit().padding(6) }
                }
                .frame(width: 56, height: 56)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                VStack(alignment: .leading, spacing: 3) {
                    Text(urls.count == 1 ? urls[0].lastPathComponent : "\(urls.count) files")
                        .font(.system(size: 17, weight: .bold)).tracking(-0.3).foregroundStyle(.white).lineLimit(1)
                        .truncationMode(.middle)
                    Text("\(size) · convert to…").font(.system(size: 12.5, weight: .medium)).foregroundStyle(Glass.muted)
                }
                Spacer(minLength: 8)
                CircleButton(symbol: "xmark", size: 34, action: close)
                    .help("Close")
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: min(4, max(formats.count, 1))), spacing: 8) {
                ForEach(formats) { f in
                    Button { pick(f) } label: {
                        VStack(spacing: 4) {
                            Image(systemName: f.symbol).font(.system(size: 17, weight: .semibold))
                            Text(f.rawValue).font(.system(size: 12.5, weight: .bold))
                            Text(f.available ? f.hint : "brew install webp")
                                .font(.system(size: 9.5, weight: .medium)).foregroundStyle(.white.opacity(0.45))
                        }
                        .foregroundStyle(.white.opacity(f.available ? 1 : 0.4))
                        .frame(maxWidth: .infinity).frame(height: 62)
                        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(.white.opacity(0.07)))
                        .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }
                    .buttonStyle(PressableStyle())
                    .disabled(!f.available)
                    .help(f.available ? "Save a \(f.rawValue) next to the original" : "WebP needs cwebp: brew install webp")
                }
            }
        }
        .padding(.horizontal, 4)
        .task(id: urls) {
            if urls.count == 1, let img = NSImage(contentsOf: urls[0]) { thumb = img }
        }
    }
}

/// "Converting to JPEG · Lyre.png" as a small chip: a progress ring, the words, and ✕ to cancel.
private struct JobChip: View {
    let job: ShelfActions.Job
    let cancel: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            JobRing(progress: job.progress).frame(width: 16, height: 16)
            Text(job.title == "AirDrop" ? "Sending with AirDrop" : job.title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.white)
            Text(job.detail).font(.system(size: 11.5, weight: .medium)).foregroundStyle(Glass.muted).lineLimit(1)
            Button(action: cancel) {
                Image(systemName: "xmark").font(.system(size: 8.5, weight: .heavy)).foregroundStyle(.white.opacity(0.8))
                    .frame(width: 18, height: 18).background(Circle().fill(.white.opacity(0.12)))
            }
            .buttonStyle(.plain)
            .help("Cancel")
        }
        .padding(.leading, 10).padding(.trailing, 5)
        .frame(height: 28)
        .background(Capsule().fill(Color(white: 0.14)))
        .overlay(Capsule().strokeBorder(.white.opacity(0.12), lineWidth: 1))
        .shadow(color: .black.opacity(0.4), radius: 8, y: 3)
    }
}

/// A job's progress: a ring that fills, or spins while it can't tell.
struct JobRing: View {
    let progress: Double?
    var tint = Color(red: 0.3, green: 0.6, blue: 1.0)
    @State private var spin = false

    var body: some View {
        ZStack {
            Circle().stroke(.white.opacity(0.15), lineWidth: 2.5)
            Circle().trim(from: 0, to: progress.map { max(0.05, $0) } ?? 0.3)
                .stroke(tint, style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                .rotationEffect(.degrees(progress == nil ? (spin ? 270 : -90) : -90))
                .animation(progress == nil ? .linear(duration: 0.9).repeatForever(autoreverses: false) : .smooth, value: spin)
                .animation(.smooth, value: progress)
        }
        .onAppear { spin = true }
    }
}
