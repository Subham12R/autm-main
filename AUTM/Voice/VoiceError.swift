import Foundation

nonisolated enum VoiceError: Error {
    case noAudioFormat
    case onDeviceUnavailable
}
