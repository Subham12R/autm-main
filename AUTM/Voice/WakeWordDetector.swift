import Foundation

/// Finds the wake phrase in a rolling transcript. Swappable (e.g. for an offline keyword
/// spotter) without touching the rest of the voice pipeline (spec 7.4).
protocol WakeWordDetector {
    /// Index just past the last occurrence of the wake phrase in `words` (normalized:
    /// lowercased, letters and digits only), searching only the last `window` words. nil if absent.
    func match(in words: [String], window: Int) -> Int?
}
