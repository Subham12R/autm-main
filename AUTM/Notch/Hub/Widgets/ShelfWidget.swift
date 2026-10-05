import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Shelf: drop anything on the notch to keep it here, drag it back out into any app. Beside it,
/// what you copied lately (click to copy again, or drag it out).
struct ShelfWidget: View {
    let shelf: ShelfStore
    let clipboard: ClipboardStore
    @State private var targeted = false

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 8) {
                header("Shelf", count: shelf.items.count) { shelf.clear() }
                if shelf.items.isEmpty {
                    dropHint
                } else {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(shelf.items) { ShelfTile(item: $0, shelf: shelf) }
                        }
                        .padding(.vertical, 2)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .glassCard(radius: 14)
            .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Glass.accent, lineWidth: targeted ? 2 : 0))
            .onDrop(of: [.fileURL, .url, .image, .plainText], isTargeted: $targeted) { providers in
                shelf.add(providers)
                return true
            }

            VStack(alignment: .leading, spacing: 6) {
                header("Copied", count: clipboard.items.count, clear: nil)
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
            .frame(width: 250)
            .padding(10)
            .glassCard(radius: 14)
        }
        .frame(maxHeight: .infinity, alignment: .top)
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

    private func header(_ title: String, count: Int, clear: (() -> Void)?) -> some View {
        HStack {
            Text(title).font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.text)
            if count > 0 { Text("\(count)").font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.faint) }
            Spacer()
            if let clear, count > 0 {
                Button("Clear", action: clear).buttonStyle(.plain)
                    .font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
            }
        }
    }
}

private struct ShelfTile: View {
    let item: ShelfStore.Item
    let shelf: ShelfStore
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
        .background(RoundedRectangle(cornerRadius: 10).fill(.white.opacity(hovering ? 0.1 : 0)))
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
