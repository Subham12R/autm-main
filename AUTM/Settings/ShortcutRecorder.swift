import AppKit
import Carbon.HIToolbox
import SwiftUI

/// A shortcut field: shows the keys; click it and press new ones. Esc cancels, Delete clears.
/// While it records, Autm's global shortcuts are paused so pressing ⌥Space lands here.
struct ShortcutRecorder: View {
    let action: ShortcutAction
    @Bindable var settings: HotkeySettings
    @State private var recording = false
    @State private var monitor: Any?
    @State private var warning: String?
    @State private var hovering = false

    var body: some View {
        VStack(alignment: .trailing, spacing: 4) {
            HStack(spacing: 6) {
                Button(action: toggle) {
                    HStack(spacing: 4) {
                        if recording {
                            Text("Press keys…")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(Glass.accent)
                                .padding(.horizontal, 10)
                                .frame(height: 24)
                        } else if let combo = settings.combo(action) {
                            ForEach(combo.caps, id: \.self) { KeyCap(key: $0) }
                        } else {
                            Text("Not set")
                                .font(.system(size: 12, weight: .medium))
                                .foregroundStyle(Glass.faint)
                                .padding(.horizontal, 10)
                                .frame(height: 24)
                        }
                    }
                    .padding(3)
                    .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .strokeBorder(recording ? Glass.accent : .white.opacity(hovering ? 0.18 : 0.0), lineWidth: 1))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .onHover { hovering = $0 }
                .help(recording ? "Press the keys, Esc to cancel, Delete to clear" : "Click to change")
                if settings.combo(action) != nil && !recording && action != .talk {
                    Button { settings.set(action, nil) } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(Glass.faint)
                    }
                    .buttonStyle(.plain)
                    .help("Remove the shortcut")
                }
            }
            if let warning {
                Text(warning).font(.system(size: 10.5)).foregroundStyle(.orange)
            }
        }
        .onDisappear(perform: stop)
    }

    private static let functionKeys: Set<UInt32> = Set([kVK_F1, kVK_F2, kVK_F3, kVK_F4, kVK_F5, kVK_F6, kVK_F7, kVK_F8,
                                                         kVK_F9, kVK_F10, kVK_F11, kVK_F12, kVK_F13, kVK_F14, kVK_F15,
                                                         kVK_F16, kVK_F17, kVK_F18, kVK_F19, kVK_F20].map { UInt32($0) })

    private func toggle() { recording ? stop() : start() }

    private func start() {
        warning = nil
        recording = true
        settings.recording = true
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            handle(event)
            return nil                                       // the keys are ours while recording
        }
    }

    private func stop() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        if recording { settings.recording = false }
        recording = false
    }

    private func handle(_ event: NSEvent) {
        let code = UInt32(event.keyCode)
        let mods = KeyCombo.carbon(event.modifierFlags.intersection([.command, .option, .shift, .control]))
        if code == UInt32(kVK_Escape) && mods == 0 { stop(); return }
        if (code == UInt32(kVK_Delete) || code == UInt32(kVK_ForwardDelete)) && mods == 0 {
            if action != .talk { settings.set(action, nil) }
            stop()
            return
        }
        // F-key codes aren't in order (F1 is 122, F20 is 90), so a list, never a range
        let isFKey = Self.functionKeys.contains(code)
        guard mods != 0 || isFKey else {
            warning = "Add ⌥, ⌃, ⇧ or ⌘ (plain keys would fire while you type)"
            return
        }
        let combo = KeyCombo(keyCode: code, modifiers: mods)
        if let other = settings.clash(combo, except: action) {
            warning = "\(combo.text) is already “\(other.title)”"
            return
        }
        warning = HotkeySettings.reserved(combo).map { "\($0); it may not reach Autm" }
        settings.set(action, combo)
        stop()
    }
}
