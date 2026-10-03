import Carbon.HIToolbox

/// A global hotkey (⌥Space to talk, ⌥Esc to stop). Carbon hot keys report both press and
/// release and need no Input Monitoring permission (spec 7.7).
final class Hotkey {
    var onDown: (() -> Void)?
    var onUp: (() -> Void)?

    private var hotKey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    fileprivate let id: UInt32

    private static var nextID: UInt32 = 1

    init() {
        id = Self.nextID
        Self.nextID += 1
    }

    func register(keyCode: UInt32 = UInt32(kVK_Space), modifiers: UInt32 = UInt32(optionKey)) {
        unregister()
        var types = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), hotkeyEventHandler, 2, &types, me, &handler)
        let hotKeyID = EventHotKeyID(signature: OSType(0x4155_544D), id: id)   // 'AUTM'
        RegisterEventHotKey(keyCode, modifiers, hotKeyID, GetApplicationEventTarget(), 0, &hotKey)
    }

    func unregister() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        if let handler { RemoveEventHandler(handler) }
        hotKey = nil
        handler = nil
    }

    fileprivate func fire(pressed: Bool) {
        pressed ? onDown?() : onUp?()
    }
}

/// Carbon delivers hot key events on the main thread's event loop. Every installed handler
/// sees every hot key, so each one only claims events carrying its own id.
nonisolated private func hotkeyEventHandler(_ next: EventHandlerCallRef?, _ event: EventRef?,
                                            _ userData: UnsafeMutableRawPointer?) -> OSStatus {
    guard let event, let userData else { return OSStatus(eventNotHandledErr) }
    var hotKeyID = EventHotKeyID()
    let status = GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                   nil, MemoryLayout<EventHotKeyID>.size, nil, &hotKeyID)
    let hotkey = Unmanaged<Hotkey>.fromOpaque(userData).takeUnretainedValue()
    guard status == noErr, hotKeyID.id == hotkey.id else { return OSStatus(eventNotHandledErr) }
    let pressed = GetEventKind(event) == UInt32(kEventHotKeyPressed)
    MainActor.assumeIsolated { hotkey.fire(pressed: pressed) }
    return noErr
}
