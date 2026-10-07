// Apple Speech (SpeechAnalyzer + SpeechTranscriber, on device) over WAV files, for the voice eval.
//   swiftc -O scripts/apple_stt.swift -o build/apple_stt && build/apple_stt a.wav b.wav ...
// Prints one JSON line per file: {"path": ..., "text": ..., "ms": ...}. Same module and options as the
// app's AnalyzerTranscriber, so the eval measures what the app hears.
import AVFoundation
import Foundation
import Speech

@available(macOS 26, *)
func transcribe(_ url: URL, locale: Locale) async throws -> String {
    let module = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [], attributeOptions: [])
    let analyzer = SpeechAnalyzer(modules: [module])
    let file = try AVAudioFile(forReading: url)
    let collect = Task { () -> String in
        var text = ""
        for try await r in module.results where r.isFinal { text += String(r.text.characters) }
        return text
    }
    try await analyzer.start(inputAudioFile: file, finishAfterFile: true)
    let text = try await collect.value
    return text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

@available(macOS 26, *)
func main() async {
    let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: "en-US")) ?? Locale(identifier: "en-US")
    let probe = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [], attributeOptions: [])
    if let req = try? await AssetInventory.assetInstallationRequest(supporting: [probe]) {
        try? await req.downloadAndInstall()
    }
    for path in CommandLine.arguments.dropFirst() {
        let t = Date()
        var out: [String: Any] = ["path": path]
        do {
            out["text"] = try await transcribe(URL(fileURLWithPath: path), locale: locale)
        } catch {
            out["text"] = ""
            out["error"] = String(describing: error)
        }
        out["ms"] = Int(Date().timeIntervalSince(t) * 1000)
        let data = try! JSONSerialization.data(withJSONObject: out)
        print(String(data: data, encoding: .utf8)!)
        fflush(stdout)
    }
}

if #available(macOS 26, *) {
    await main()
} else {
    FileHandle.standardError.write("needs macOS 26\n".data(using: .utf8)!)
    exit(1)
}
