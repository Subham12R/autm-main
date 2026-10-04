import AppKit
import ApplicationServices
import AVFoundation
import CoreGraphics
import ScreenCaptureKit
import Speech

/// One macOS privacy permission AUTM needs (spec section 10).
enum Permission: String, CaseIterable, Identifiable {
    case accessibility, screenRecording, microphone, speech

    enum Status: Equatable {
        case granted, denied, notDetermined
    }

    var id: String { rawValue }

    var title: String {
        switch self {
        case .accessibility: "Accessibility"
        case .screenRecording: "Screen Recording"
        case .microphone: "Microphone"
        case .speech: "Speech Recognition"
        }
    }

    var purpose: String {
        switch self {
        case .accessibility: "Read what's on screen in your apps, then click and type for you."
        case .screenRecording: "Take a quick look at a window when the app's structure isn't enough."
        case .microphone: "Hear you when you hold the talk key or say the wake word."
        case .speech: "Turn your voice into text, entirely on this Mac."
        }
    }

    var symbol: String {
        switch self {
        case .accessibility: "accessibility"
        case .screenRecording: "rectangle.dashed.badge.record"
        case .microphone: "mic.fill"
        case .speech: "waveform"
        }
    }

    /// Desktop control needs these; voice permissions are optional.
    var isRequired: Bool { self == .accessibility || self == .screenRecording }

    /// SpeechAnalyzer (macOS 26+) transcribes on-device without Speech Recognition permission.
    var isRelevant: Bool {
        if self == .speech, #available(macOS 26, *) { return false }
        return true
    }

    static var relevant: [Permission] { allCases.filter(\.isRelevant) }

    var settingsURL: URL {
        let pane = switch self {
        case .accessibility: "Privacy_Accessibility"
        case .screenRecording: "Privacy_ScreenCapture"
        case .microphone: "Privacy_Microphone"
        case .speech: "Privacy_SpeechRecognition"
        }
        return URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)")!
    }

    /// Accessibility and Screen Recording can't report "denied", only granted or not.
    var currentStatus: Status {
        switch self {
        case .accessibility:
            return AXIsProcessTrusted() ? .granted : .notDetermined
        case .screenRecording:
            // CGPreflight caches "no" until the app relaunches; ScreenCaptureKit works as soon as you
            // allow it, so a successful probe (ScreenAccess) counts too
            return CGPreflightScreenCaptureAccess() || ScreenAccess.probedGranted ? .granted : .notDetermined
        case .microphone:
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized: return .granted
            case .notDetermined: return .notDetermined
            default: return .denied
            }
        case .speech:
            switch SFSpeechRecognizer.authorizationStatus() {
            case .authorized: return .granted
            case .notDetermined: return .notDetermined
            default: return .denied
            }
        }
    }

    /// Show the system prompt when macOS still allows one, otherwise open the right Settings pane.
    func request() {
        switch self {
        case .accessibility:
            // registers AUTM in the Accessibility list, then the user flips the switch in Settings
            let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
            if !AXIsProcessTrustedWithOptions(options) { openSettings() }
        case .screenRecording:
            ScreenAccess.requested = true
            if !CGRequestScreenCaptureAccess() { openSettings() }
        case .microphone:
            if currentStatus == .notDetermined {
                Task { _ = await AVCaptureDevice.requestAccess(for: .audio) }
            } else {
                openSettings()
            }
        case .speech:
            if currentStatus == .notDetermined {
                SFSpeechRecognizer.requestAuthorization { @Sendable _ in }
            } else {
                openSettings()
            }
        }
    }

    func openSettings() {
        NSWorkspace.shared.open(settingsURL)
    }
}


/// Screen Recording, as ScreenCaptureKit sees it right now. Probed only after you asked for it
/// (probing before that would show the system prompt on its own).
enum ScreenAccess {
    private static let key = "screenAccess.requested"
    nonisolated(unsafe) private(set) static var probedGranted = false
    nonisolated(unsafe) private static var probing = false

    static var requested: Bool {
        get { UserDefaults.standard.bool(forKey: key) }
        set { UserDefaults.standard.set(newValue, forKey: key) }
    }

    /// One SCShareableContent call: succeeds only with access.
    static func probe() async {
        guard !probing, !probedGranted, requested || CGPreflightScreenCaptureAccess() else { return }
        probing = true
        defer { probing = false }
        do {
            _ = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            probedGranted = true
        } catch {
            probedGranted = false
        }
    }
}
