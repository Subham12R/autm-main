import AppKit
import Observation
import SwiftUI
import UniformTypeIdentifiers

/// The Basket: jiggle anything you're dragging and a small tray appears where the pointer is. Drop
/// it there to hold it while you go find where it belongs, then drag it back out. ✕ empties it;
/// ⌄ moves what's in it to the Shelf.
@MainActor
final class Basket {
    static let shared = Basket()

    let store = BasketStore()
    private var panel: NSPanel?
    // jiggle detection
    private var lastX: CGFloat?
    private var lastDir = 0
    private var flips: [Date] = []

    /// Called for every drag movement while something is being dragged.
    func dragMoved(to point: NSPoint, carrying: Bool) {
        guard carrying, Appearance.shared.basket else { lastX = nil; return }
        defer { lastX = point.x }
        guard let lastX else { return }
        let dx = point.x - lastX
        guard abs(dx) > 6 else { return }
        let dir = dx > 0 ? 1 : -1
        if dir != lastDir {
            lastDir = dir
            flips.append(.now)
            flips.removeAll { Date.now.timeIntervalSince($0) > 0.6 }
            if flips.count >= 4 {
                flips.removeAll()
                show(at: point)
            }
        }
    }

    func dragEnded() {
        lastX = nil
        flips.removeAll()
        if store.items.isEmpty { hide() }
    }

    func show(at point: NSPoint) {
        let size = NSSize(width: 230, height: 210)
        let origin = NSPoint(x: point.x - size.width / 2, y: point.y - size.height - 30)
        if let panel {
            panel.setFrameOrigin(origin)
            panel.orderFrontRegardless()
            return
        }
        let p = NSPanel(contentRect: NSRect(origin: origin, size: size), styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        p.isFloatingPanel = true
        p.level = .floating
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        p.isMovableByWindowBackground = true
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        p.contentView = NSHostingView(rootView: BasketView(store: store, close: { [weak self] in
            self?.store.items.removeAll()
            self?.hide()
        }, toShelf: { [weak self] in
            self?.moveToShelf?(self?.store.items.map(\.url) ?? [])
            self?.store.items.removeAll()
            self?.hide()
        }))
        p.alphaValue = 0
        p.orderFrontRegardless()
        NSAnimationContext.runAnimationGroup { $0.duration = 0.18; p.animator().alphaValue = 1 }
        panel = p
    }

    /// The Shelf takes what's in the basket (set by the hub).
    var moveToShelf: (([URL]) -> Void)?

    func hide() {
        guard let p = panel else { return }
        panel = nil
        NSAnimationContext.runAnimationGroup({ $0.duration = 0.15; p.animator().alphaValue = 0 }) { p.orderOut(nil) }
    }
}

@Observable
final class BasketStore {
    struct Item: Identifiable, Equatable {
        let id = UUID()
        let url: URL
    }
    var items: [Item] = []

    func add(_ providers: [NSItemProvider]) {
        for p in providers where p.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            _ = p.loadObject(ofClass: URL.self) { [weak self] url, _ in
                guard let url else { return }
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        guard let self, !self.items.contains(where: { $0.url == url }) else { return }
                        self.items.append(Item(url: url))
                    }
                }
            }
        }
    }
}

private struct BasketView: View {
    let store: BasketStore
    let close: () -> Void
    let toShelf: () -> Void
    @State private var over = false

    var body: some View {
        VStack(spacing: 0) {
            Capsule().fill(.white.opacity(0.25)).frame(width: 40, height: 5).padding(.top, 8)
            HStack {
                round("xmark", action: close).help("Empty the basket")
                Spacer()
                round("chevron.down", action: toShelf).help("Move to the Shelf").opacity(store.items.isEmpty ? 0.4 : 1)
                    .disabled(store.items.isEmpty)
            }
            .padding(.horizontal, 12)
            Spacer(minLength: 0)
            if store.items.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "tray.and.arrow.down.fill")
                        .font(.system(size: 34, weight: .medium))
                        .foregroundStyle(.white.opacity(over ? 0.9 : 0.45))
                    Text("Drop files here").font(.system(size: 16, weight: .bold)).foregroundStyle(.white.opacity(over ? 0.9 : 0.5))
                }
            } else {
                ZStack {
                    ForEach(Array(store.items.suffix(4).enumerated()), id: \.element.id) { i, item in
                        Image(nsImage: Self.preview(item.url))
                            .resizable().scaledToFit()
                            .frame(width: 84, height: 84)
                            .rotationEffect(.degrees(Double(i - 1) * 7))
                            .offset(x: CGFloat(i) * 8)
                            .onDrag { NSItemProvider(contentsOf: item.url) ?? NSItemProvider() }
                    }
                }
                Text(store.items.count == 1 ? store.items[0].url.lastPathComponent : "\(store.items.count) items")
                    .font(.system(size: 12.5, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                    .padding(.top, 6)
                    .padding(.horizontal, 12)
            }
            Spacer(minLength: 0)
        }
        .frame(width: 230, height: 210)
        .background(RoundedRectangle(cornerRadius: 34, style: .continuous).fill(Color(white: over ? 0.18 : 0.13)))
        .overlay(RoundedRectangle(cornerRadius: 34, style: .continuous).strokeBorder(.white.opacity(over ? 0.3 : 0.08), lineWidth: 1))
        .scaleEffect(over ? 1.03 : 1)
        .animation(.spring(response: 0.3, dampingFraction: 0.7), value: over)
        .animation(.spring(response: 0.3, dampingFraction: 0.8), value: store.items)
        .onDrop(of: [.fileURL], isTargeted: $over) { store.add($0); return true }
        .environment(\.colorScheme, .dark)
    }

    private func round(_ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 13, weight: .bold)).foregroundStyle(.white.opacity(0.85))
                .frame(width: 34, height: 34).background(Circle().fill(.white.opacity(0.12)))
        }
        .buttonStyle(PressableStyle())
    }

    private static func preview(_ url: URL) -> NSImage {
        let ext = url.pathExtension.lowercased()
        if ["png", "jpg", "jpeg", "heic", "gif", "webp", "tiff"].contains(ext), let img = NSImage(contentsOf: url) { return img }
        return NSWorkspace.shared.icon(forFile: url.path)
    }
}
