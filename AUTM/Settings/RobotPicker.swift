import AppKit
import SwiftUI

/// The live robot next to its four shapes, then its colors, antenna and speed. Every change is saved right
/// away and every robot (notch included) follows it; the preview hops when you change something, or click it.
struct RobotPicker: View {
    var saved = SavedRobotLook()                       // not private, or the memberwise init would be too (Settings builds RobotPicker())
    @State private var pokes = 0

    var body: some View {
        let look = saved.value
        VStack(spacing: 0) {
            HStack(spacing: 20) {
                Button { pokes += 1 } label: {
                    RobotHeadView(size: 92, mood: .idle, pokes: pokes)
                        .frame(width: 112, height: 112)
                        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(.black.opacity(0.4)))
                        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous)
                            .strokeBorder(.white.opacity(0.08), lineWidth: 1))
                        .contentShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                }
                .buttonStyle(.plain)
                .help("Give it a poke")
                VStack(alignment: .leading, spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Shape")
                            .font(.system(size: 13.5, weight: .medium))
                            .tracking(-0.2)
                            .foregroundStyle(Glass.text)
                        Text(look.shape.title)
                            .font(.system(size: 11.5))
                            .tracking(-0.05)
                            .foregroundStyle(Glass.muted)
                    }
                    HStack(spacing: 10) {
                        ForEach(RobotShapeKind.allCases) { s in
                            ShapeTile(look: look, shape: s, selected: s == look.shape) { saved.shape = s.rawValue }
                        }
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(16)
            RowDivider()
            SwatchRow(title: "Shell", swatches: RobotLook.shells, hex: saved.$shell)
            RowDivider()
            SwatchRow(title: "Trim", detail: "The ears and the antenna's collar", swatches: RobotLook.trims, hex: saved.$trim)
            RowDivider()
            SwatchRow(title: "Screen", detail: "The LEDs of its face", swatches: RobotLook.screens, hex: saved.$screen)
            RowDivider()
            GlassRow(title: "Antenna", detail: "Its light changes with what Autm is doing. The closed notch keeps only the knob") {
                Toggle("", isOn: saved.$antenna).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Speed", detail: "How lively every move is") {
                GlassSegments(options: RobotSpeed.allCases, title: \.title,
                              selection: Binding(get: { RobotSpeed(rawValue: saved.speed) ?? .normal },
                                                 set: { saved.speed = $0.rawValue }))
            }
        }
        .onChange(of: look) { pokes += 1 }
    }
}

/// One shape: a still head in the current colors, ringed in the accent when picked.
private struct ShapeTile: View {
    let look: RobotLook
    let shape: RobotShapeKind
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            RobotHeadView(look: { var l = look; l.shape = shape; return l }(), size: 38, paused: true, followsPointer: false)
                .frame(width: 48, height: 48)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(.white.opacity(hovering ? 0.12 : 0.05)))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(selected ? Glass.accent : .white.opacity(0.1), lineWidth: selected ? 2 : 1))
                .scaleEffect(hovering && !selected ? 1.05 : 1)
                .animation(.spring(response: 0.25, dampingFraction: 0.7), value: hovering)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(shape.title)
        .accessibilityLabel("\(shape.title) head")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// A row of preset colors and a custom one (the system color panel).
private struct SwatchRow: View {
    let title: String
    var detail: String?
    let swatches: [RobotLook.Swatch]
    @Binding var hex: String

    var body: some View {
        let preset = swatches.first { $0.hex.caseInsensitiveCompare(hex) == .orderedSame }
        GlassRow(title: title, detail: [detail, preset?.title ?? "Custom"].compactMap { $0 }.joined(separator: " · ")) {
            HStack(spacing: 6) {
                ForEach(swatches) { s in
                    Dot(fill: AnyShapeStyle(Self.color(s.hex)), selected: s.id == preset?.id) { hex = s.hex }
                        .help(s.title)
                        .accessibilityLabel(s.title)
                }
                Dot(fill: AnyShapeStyle(AngularGradient(colors: [.red, .yellow, .green, .cyan, .blue, .purple, .red],
                                                        center: .center)),
                    selected: preset == nil) {
                    ColorPanel.open(Self.color(hex)) { hex = $0 }
                }
                .help("Pick any color")
                .accessibilityLabel("Custom color")
            }
        }
    }

    static func color(_ hex: String) -> Color {
        let c = RGB8(hex: hex) ?? RGB8(128, 128, 128)
        return Color(red: c.r / 255, green: c.g / 255, blue: c.b / 255)
    }

    private struct Dot: View {
        let fill: AnyShapeStyle
        let selected: Bool
        let action: () -> Void

        var body: some View {
            Button(action: action) {
                Circle().fill(fill)
                    .overlay(Circle().strokeBorder(.white.opacity(0.18), lineWidth: 0.5))
                    .frame(width: 18, height: 18)
                    .overlay(Circle().strokeBorder(.white, lineWidth: selected ? 1.5 : 0).padding(-3))
                    .padding(3)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(selected ? .isSelected : [])
        }
    }
}

/// The shared color panel, reporting each pick as an sRGB hex string.
@MainActor
private final class ColorPanel: NSObject {
    private static let shared = ColorPanel()
    private var onPick: ((String) -> Void)?

    static func open(_ color: Color, onPick: @escaping (String) -> Void) {
        let panel = NSColorPanel.shared
        shared.onPick = nil                              // setting the color below fires the action
        panel.showsAlpha = false
        panel.color = NSColor(color)
        panel.setTarget(shared)
        panel.setAction(#selector(changed(_:)))
        shared.onPick = onPick
        NSApp.activate()
        panel.orderFront(nil)
    }

    @objc private func changed(_ panel: NSColorPanel) {
        guard let c = panel.color.usingColorSpace(.sRGB) else { return }
        onPick?(RGB8(Double(c.redComponent) * 255, Double(c.greenComponent) * 255, Double(c.blueComponent) * 255).hex)
    }
}
