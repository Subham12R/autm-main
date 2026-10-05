import SwiftUI

/// Clipboard history as cards: links, pictures, colors and text, newest first, pinned ones kept.
/// Click a card to copy it again; drag it into any app. Search narrows them down.
struct ClipboardWidget: View {
    let store: ClipboardStore
    @State private var query = ""
    @State private var searching = false
    @State private var pinnedOnly = false

    private var shown: [ClipboardStore.Item] {
        store.items.filter { item in
            (!pinnedOnly || item.pinned)
                && (query.isEmpty || item.text.localizedCaseInsensitiveContains(query) || (item.app ?? "").localizedCaseInsensitiveContains(query))
        }
        .sorted { $0.pinned && !$1.pinned }
    }

    var body: some View {
        VStack(spacing: 10) {
            HStack(spacing: 8) {
                Spacer()
                ToolbarCircle(symbol: "magnifyingglass", on: searching) { searching.toggle(); if !searching { query = "" } }
                ToolbarCircle(symbol: pinnedOnly ? "pin.fill" : "pin", on: pinnedOnly) { pinnedOnly.toggle() }
                if searching {
                    TextField("Search", text: $query)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12.5, weight: .medium))
                        .padding(.horizontal, 12).frame(width: 160, height: 28)
                        .background(Capsule().fill(.white.opacity(0.1)))
                        .transition(.opacity.combined(with: .scale(scale: 0.9, anchor: .leading)))
                } else {
                    Label("Clipboard", systemImage: "clock.arrow.circlepath")
                        .font(.system(size: 12.5, weight: .semibold)).foregroundStyle(.white)
                        .padding(.horizontal, 12).frame(height: 28)
                        .background(Capsule().fill(.white.opacity(0.1)))
                }
                ToolbarCircle(symbol: "trash", on: false) { store.clearUnpinned() }
                    .help("Clear (pinned ones stay)")
                Spacer()
            }
            .animation(.spring(response: 0.3, dampingFraction: 0.85), value: searching)
            if shown.isEmpty {
                HubEmpty(symbol: "doc.on.clipboard", text: query.isEmpty ? "What you copy shows up here. Passwords never do." : "Nothing matches")
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) {
                        ForEach(shown) { ClipCard(item: $0, store: store) }
                    }
                    .padding(.vertical, 2)
                }
            }
        }
    }
}

private struct ToolbarCircle: View {
    let symbol: String
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(.white.opacity(on ? 1 : 0.75))
                .frame(width: 28, height: 28)
                .background(Circle().fill(.white.opacity(on ? 0.2 : 0.1)))
        }
        .buttonStyle(PressableStyle())
    }
}

private struct ClipCard: View {
    let item: ClipboardStore.Item
    let store: ClipboardStore
    @State private var hovering = false
    @State private var copied = false

    var body: some View {
        Button {
            store.copy(item)
            copied = true
            Task { try? await Task.sleep(for: .seconds(1)); copied = false }
        } label: {
            ZStack(alignment: .bottom) {
                face
                    .frame(width: 150, height: 150)
                    .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                Label(copied ? "Copied" : chip, systemImage: copied ? "checkmark" : chipSymbol)
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 10).frame(height: 24)
                    .background(Capsule().fill(.black.opacity(0.55)))
                    .padding(.bottom, 8)
            }
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(.white.opacity(hovering ? 0.5 : 0.1), lineWidth: hovering ? 1.5 : 1))
            .overlay(alignment: .topTrailing) {
                if hovering || item.pinned {
                    HStack(spacing: 4) {
                        Button { store.togglePin(item) } label: {
                            Image(systemName: item.pinned ? "pin.fill" : "pin").font(.system(size: 10, weight: .bold))
                                .frame(width: 22, height: 22).background(Circle().fill(.black.opacity(0.55)))
                        }
                        .buttonStyle(.plain)
                        if hovering {
                            Button { store.remove(item) } label: {
                                Image(systemName: "xmark").font(.system(size: 9, weight: .bold))
                                    .frame(width: 22, height: 22).background(Circle().fill(.black.opacity(0.55)))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .foregroundStyle(.white)
                    .padding(6)
                }
            }
            .scaleEffect(hovering ? 1.02 : 1)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.spring(response: 0.25, dampingFraction: 0.75), value: hovering)
        .onDrag {
            if item.kind == .image, let image = item.image { return NSItemProvider(object: image) }
            return NSItemProvider(object: item.text as NSString)
        }
        .help("Click to copy; drag into any app")
    }

    private var chip: String {
        switch item.kind {
        case .link: "Link"
        case .color: "Color"
        case .image: item.app ?? "Image"
        case .text: item.app ?? "Text"
        }
    }

    private var chipSymbol: String {
        switch item.kind {
        case .link: "link"
        case .color: "paintpalette.fill"
        case .image: "photo"
        case .text: "text.alignleft"
        }
    }

    @ViewBuilder private var face: some View {
        switch item.kind {
        case .image:
            if let img = item.image { Image(nsImage: img).resizable().scaledToFill() } else { Color.gray }
        case .color:
            ZStack {
                item.color ?? .gray
                Text(item.text.uppercased().hasPrefix("#") ? item.text.uppercased() : "#" + item.text.uppercased())
                    .font(.system(size: 18, weight: .bold).monospaced())
                    .foregroundStyle(.white)
                    .shadow(color: .black.opacity(0.3), radius: 3)
            }
        case .link:
            VStack(alignment: .leading, spacing: 6) {
                Image(systemName: "globe").font(.system(size: 22, weight: .semibold)).foregroundStyle(Color(red: 0.4, green: 0.65, blue: 1.0))
                Text(URL(string: item.text)?.host() ?? item.text)
                    .font(.system(size: 13, weight: .bold)).foregroundStyle(.white).lineLimit(2)
                Text(item.text).font(.system(size: 10.5)).foregroundStyle(Glass.muted).lineLimit(3)
                Spacer(minLength: 0)
            }
            .padding(12)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(Color(white: 0.11))
        case .text:
            Text(item.text)
                .font(.system(size: 12.5, weight: .medium))
                .foregroundStyle(.white.opacity(0.9))
                .lineLimit(7)
                .padding(12)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .background(Color(white: 0.11))
        }
    }
}
