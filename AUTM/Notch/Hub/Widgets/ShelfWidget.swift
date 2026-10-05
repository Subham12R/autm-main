import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Shelf: drop anything on the notch to keep it here, drag it back out into any app. Beside it,
/// what you copied lately (click to copy again, or drag it out).
struct ShelfWidget: View {
    let shelf: ShelfStore
    let clipboard: ClipboardStore
    var actions: ShelfActions? = nil
    @State private var targeted = false
    @State private var dragging = false
    @State private var selected = Set<ShelfStore.Item.ID>()

    var body: some View {
        ZStack {
            content
                .opacity(dragging ? 0.15 : 1)
                .blur(radius: dragging ? 6 : 0)
            if dragging, let actions {
                DropZones(shelf: shelf, actions: actions)
                    .transition(.opacity.combined(with: .scale(scale: 0.96)))
            }
            if let job = actions?.job {
                JobPill(job: job) { actions?.cancel() }
                    .transition(.opacity.combined(with: .scale(scale: 0.96)))
            }
        }
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: dragging)
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: actions?.job)
        // anything dragged over the shelf: zones to keep it, AirDrop it, zip it or convert it
        .onDrop(of: [.fileURL, .url, .image, .plainText], isTargeted: $dragging) { providers in
            shelf.add(providers)
            return true
        }
    }

    private var chosen: [ShelfStore.Item] { shelf.items.filter { selected.contains($0.id) && $0.kind == .file } }

    private var content: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("Shelf").font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.text)
                    if !shelf.items.isEmpty {
                        Text("\(shelf.items.count)").font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.faint)
                    }
                    Spacer()
                    if !shelf.items.isEmpty {
                        Button(selected.count == shelf.items.count ? "Select none" : "Select all") {
                            selected = selected.count == shelf.items.count ? [] : Set(shelf.items.map(\.id))
                        }
                        .buttonStyle(.plain).font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
                        Button("Clear") { shelf.clear(); selected = [] }.buttonStyle(.plain)
                            .font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
                    }
                }
                if shelf.items.isEmpty {
                    dropHint
                } else {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(shelf.items) { item in
                                ShelfTile(item: item, shelf: shelf, selected: selected.contains(item.id)) {
                                    if selected.contains(item.id) { selected.remove(item.id) } else { selected.insert(item.id) }
                                }
                            }
                        }
                        .padding(.vertical, 2)
                    }
                    if !selected.isEmpty, let actions { actionBar(actions) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .glassCard(radius: 14)

            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("Copied").font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.text)
                    if !clipboard.items.isEmpty {
                        Text("\(clipboard.items.count)").font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.faint)
                    }
                    Spacer()
                }
                if clipboard.items.isEmpty {
                    Text("What you copy shows up here. Passwords never do.")
                        .font(.system(size: 11.5)).foregroundStyle(Glass.faint)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                } else {
                    ScrollView(showsIndicators: false) {
                        VStack(spacing: 4) {
                            ForEach(Array(clipboard.items.prefix(12).enumerated()), id: \.element.id) { i, item in
                                ClipRow(text: item.text, copied: item.copied) { _ = clipboard.restore(i + 1) }
                                    .onDrag { NSItemProvider(object: item.text as NSString) }
                            }
                        }
                    }
                }
            }
            .frame(width: 230)
            .padding(10)
            .glassCard(radius: 14)
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    /// For the selected files: zip, convert, AirDrop, show, remove.
    private func actionBar(_ actions: ShelfActions) -> some View {
        let urls = chosen.compactMap(\.url)
        let formats = ShelfActions.formats(for: urls)
        return HStack(spacing: 6) {
            Text("\(selected.count) selected").font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
            Spacer(minLength: 4)
            ActionChip(symbol: "doc.zipper", title: "Zip") { actions.zip(urls) }.disabled(urls.isEmpty)
            if !formats.isEmpty {
                Menu {
                    ForEach(formats) { f in Button(f.rawValue) { actions.convert(urls, to: f) } }
                } label: {
                    Label("Convert", systemImage: "arrow.triangle.2.circlepath")
                }
                .menuStyle(.borderlessButton).fixedSize()
                .font(.system(size: 11.5, weight: .semibold))
            }
            ActionChip(symbol: "dot.radiowaves.left.and.right", title: "AirDrop") {
                NSSharingService(named: .sendViaAirDrop)?.perform(withItems: urls)
            }
            .disabled(urls.isEmpty)
            ActionChip(symbol: "trash", title: "") {
                for id in selected { shelf.remove(id) }
                selected = []
            }
            .help("Remove from the shelf")
        }
    }

    private var dropHint: some View {
        VStack(spacing: 6) {
            Image(systemName: "tray.and.arrow.down")
                .font(.system(size: 22, weight: .medium))
                .foregroundStyle(targeted ? Glass.accent : Glass.muted)
            Text("Drop files, images, links or text here, or onto the notch")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Glass.muted)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RoundedRectangle(cornerRadius: 10).strokeBorder(.white.opacity(0.15), style: StrokeStyle(lineWidth: 1, dash: [4, 4])))
    }
}

private struct ShelfTile: View {
    let item: ShelfStore.Item
    let shelf: ShelfStore
    var selected = false
    var toggle: () -> Void = {}
    @State private var hovering = false

    var body: some View {
        VStack(spacing: 5) {
            icon.frame(width: 44, height: 44)
            Text(item.title)
                .font(.system(size: 10.5, weight: .medium))
                .foregroundStyle(Glass.text.opacity(0.9))
                .lineLimit(2)
                .multilineTextAlignment(.center)
                .frame(width: 76)
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 10).fill(.white.opacity(selected ? 0.14 : hovering ? 0.1 : 0)))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(selected ? Color(red: 0.3, green: 0.6, blue: 1.0) : .clear, lineWidth: 1.5))
        .overlay(alignment: .bottom) {
            if selected {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(.white, Color(red: 0.2, green: 0.5, blue: 1.0))
                    .offset(y: -18)
                    .transition(.scale.combined(with: .opacity))
            }
        }
        .animation(.spring(response: 0.25, dampingFraction: 0.7), value: selected)
        .overlay(alignment: .topTrailing) {
            if hovering {
                Button { shelf.remove(item.id) } label: {
                    Image(systemName: "xmark.circle.fill").font(.system(size: 13)).foregroundStyle(.white.opacity(0.8))
                }
                .buttonStyle(.plain)
                .help("Remove from the shelf")
            }
        }
        .onHover { hovering = $0 }
        .onTapGesture(count: 2) { shelf.open(item) }
        .onTapGesture { toggle() }
        .onDrag { shelf.provider(for: item) }
        .help(item.kind == .text ? item.value : item.value)
        .contextMenu {
            Button("Open") { shelf.open(item) }
            Button("Copy") { shelf.copy(item) }
            if item.kind == .file { Button("Show in Finder") { shelf.reveal(item) } }
            Button("AirDrop") { shelf.airDrop(item) }
            Divider()
            Button("Remove", role: .destructive) { shelf.remove(item.id) }
        }
    }

    @ViewBuilder private var icon: some View {
        switch item.kind {
        case .file:
            Image(nsImage: Self.thumbnail(item.value)).resizable().scaledToFit()
        case .link:
            Image(systemName: "link").font(.system(size: 20, weight: .semibold)).foregroundStyle(Glass.text)
                .frame(width: 40, height: 40).background(RoundedRectangle(cornerRadius: 9).fill(.white.opacity(0.1)))
        case .text:
            Image(systemName: "text.alignleft").font(.system(size: 18, weight: .semibold)).foregroundStyle(Glass.text)
                .frame(width: 40, height: 40).background(RoundedRectangle(cornerRadius: 9).fill(.white.opacity(0.1)))
        }
    }

    /// Images show themselves (small); everything else its Finder icon.
    private static func thumbnail(_ path: String) -> NSImage {
        let ext = (path as NSString).pathExtension.lowercased()
        if ["png", "jpg", "jpeg", "heic", "gif", "webp", "tiff"].contains(ext),
           let attrs = try? FileManager.default.attributesOfItem(atPath: path),
           (attrs[.size] as? Int ?? .max) < 20_000_000, let img = NSImage(contentsOfFile: path) {
            return img
        }
        return NSWorkspace.shared.icon(forFile: path)
    }
}

private struct ClipRow: View {
    let text: String
    let copied: Date
    let copy: () -> Void
    @State private var hovering = false
    @State private var done = false

    var body: some View {
        Button {
            copy()
            done = true
            Task { try? await Task.sleep(for: .seconds(1)); done = false }
        } label: {
            HStack(spacing: 6) {
                Text(text.replacingOccurrences(of: "\n", with: " "))
                    .font(.system(size: 11.5))
                    .foregroundStyle(Glass.text.opacity(0.9))
                    .lineLimit(1)
                Spacer(minLength: 4)
                Text(done ? "Copied" : copied.formatted(.relative(presentation: .numeric, unitsStyle: .narrow)))
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(done ? Glass.accent : Glass.faint)
            }
            .padding(.horizontal, 8)
            .frame(height: 26)
            .background(RoundedRectangle(cornerRadius: 7).fill(.white.opacity(hovering ? 0.1 : 0.04)))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help("Click to copy again; drag it into any app")
    }
}


private struct ActionChip: View {
    let symbol: String
    let title: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: symbol).font(.system(size: 10.5, weight: .semibold))
                if !title.isEmpty { Text(title).font(.system(size: 11.5, weight: .semibold)) }
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 9).frame(height: 24)
            .background(Capsule().fill(.white.opacity(0.1)))
        }
        .buttonStyle(PressableStyle())
    }
}

/// While something is dragged over the shelf: Keep, AirDrop, Zip, Convert, each a drop target.
private struct DropZones: View {
    let shelf: ShelfStore
    let actions: ShelfActions

    var body: some View {
        HStack(spacing: 10) {
            Zone(symbol: "tray.and.arrow.down", title: "Keep") { shelf.add($0) }
            Zone(symbol: "dot.radiowaves.left.and.right", title: "AirDrop") { providers in
                Self.urls(providers) { NSSharingService(named: .sendViaAirDrop)?.perform(withItems: $0) }
            }
            Zone(symbol: "doc.zipper", title: "Zip") { providers in Self.urls(providers) { actions.zip($0) } }
            Zone(symbol: "arrow.triangle.2.circlepath", title: "Convert") { providers in
                Self.urls(providers) { urls in
                    if let f = ShelfActions.formats(for: urls).first { actions.convert(urls, to: f) } else { shelf.add(providers) }
                }
            }
        }
        .padding(.vertical, 6)
    }

    /// The file URLs in a drop, delivered on the main actor.
    static func urls(_ providers: [NSItemProvider], then: @escaping @MainActor ([URL]) -> Void) {
        var found: [URL] = []
        let group = DispatchGroup()
        for p in providers where p.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            group.enter()
            _ = p.loadObject(ofClass: URL.self) { url, _ in
                if let url { DispatchQueue.main.async { found.append(url) } }
                group.leave()
            }
        }
        group.notify(queue: .main) { MainActor.assumeIsolated { if !found.isEmpty { then(found) } } }
    }

    private struct Zone: View {
        let symbol: String
        let title: String
        let drop: ([NSItemProvider]) -> Void
        @State private var over = false

        var body: some View {
            VStack(spacing: 8) {
                Image(systemName: symbol).font(.system(size: 22, weight: .semibold))
                Text(title).font(.system(size: 13, weight: .bold))
            }
            .foregroundStyle(.white.opacity(over ? 1 : 0.8))
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(.white.opacity(over ? 0.16 : 0.06)))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(.white.opacity(over ? 0.35 : 0.08), lineWidth: 1))
            .scaleEffect(over ? 1.04 : 1)
            .animation(.spring(response: 0.25, dampingFraction: 0.7), value: over)
            .onDrop(of: [.fileURL, .url, .image, .plainText], isTargeted: $over) { providers in
                drop(providers)
                return true
            }
        }
    }
}

/// "Converting to JPEG · Lyre.png" with its progress ring and Cancel.
private struct JobPill: View {
    let job: ShelfActions.Job
    let cancel: () -> Void
    @State private var spin = false

    var body: some View {
        HStack(spacing: 16) {
            ZStack {
                Circle().stroke(.white.opacity(0.12), lineWidth: 5)
                Circle().trim(from: 0, to: job.progress.map { max(0.04, $0) } ?? 0.3)
                    .stroke(Color(red: 0.25, green: 0.55, blue: 1.0), style: StrokeStyle(lineWidth: 5, lineCap: .round))
                    .rotationEffect(.degrees(job.progress == nil ? (spin ? 270 : -90) : -90))
                    .animation(job.progress == nil ? .linear(duration: 1).repeatForever(autoreverses: false) : .smooth, value: spin)
            }
            .frame(width: 52, height: 52)
            .onAppear { spin = true }
            VStack(alignment: .leading, spacing: 2) {
                Text(job.title).font(.system(size: 17, weight: .bold)).foregroundStyle(.white)
                Text(job.detail).font(.system(size: 13, weight: .medium)).foregroundStyle(Glass.muted).lineLimit(1)
            }
            Spacer()
            Button(action: cancel) {
                Text("Cancel").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                    .padding(.horizontal, 18).frame(height: 36)
                    .background(Capsule().fill(.white.opacity(0.12)))
            }
            .buttonStyle(PressableStyle())
        }
        .padding(.horizontal, 22)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Color.black.opacity(0.85)))
    }
}
