import AppKit

/// Sends files with AirDrop and says how it went. The service has to stay alive until AirDrop reports
/// back: one released right after `perform` closes its window before you can pick a device (the bug that
/// made the Shelf's AirDrop do nothing). While it sends, the closed notch shows it like a Shelf job.
@MainActor
final class AirDropSender: NSObject, NSSharingServiceDelegate {
    static let shared = AirDropSender()

    /// Shows "Sending with AirDrop" in the closed notch (set by HubModel).
    weak var actions: ShelfActions?
    private var service: NSSharingService?
    private var name = ""

    func send(_ items: [Any]) {
        let items = items.map { item -> Any in
            guard let url = item as? URL, url.isFileURL else { return item }
            return (url as NSURL).filePathURL ?? url.standardizedFileURL     // Finder can hand over /.file/id= URLs
        }
        guard !items.isEmpty else { return }
        guard let service = NSSharingService(named: .sendViaAirDrop), service.canPerform(withItems: items) else {
            FileLog.write("airdrop", "unavailable for \(items.count) item(s)")
            ActivityCenter.shared.show(ActivityBanner(symbol: "dot.radiowaves.left.and.right", tint: .rose,
                                                      title: "AirDrop isn't available",
                                                      subtitle: "Turn on Wi-Fi and Bluetooth, then try again", seconds: 4))
            return
        }
        let urls = items.compactMap { $0 as? URL }
        name = urls.count == 1 ? urls[0].lastPathComponent : urls.isEmpty ? "\(items.count) items" : "\(urls.count) files"
        service.delegate = self
        self.service = service                          // kept until AirDrop says it's done
        actions?.external(ShelfActions.Job(title: "AirDrop", detail: name, progress: nil))
        FileLog.write("airdrop", "sending \(items.count) item(s)")
        NSApp.activate()                                 // its window shows for the app in front
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { service.perform(withItems: items) }
    }

    private func finish(sent: Bool, error: Error? = nil) {
        actions?.external(nil)
        service = nil
        if sent {
            FileLog.write("airdrop", "sent")
            ActivityCenter.shared.show(ActivityBanner(symbol: "checkmark.circle.fill", tint: .blue, title: name,
                                                      subtitle: "Sent with AirDrop", seconds: 3.5))
        } else if let error, (error as NSError).code != NSUserCancelledError {
            FileLog.write("airdrop", "failed: \((error as NSError).domain) \((error as NSError).code)")
            ActivityCenter.shared.show(ActivityBanner(symbol: "exclamationmark.triangle.fill", tint: .rose, title: "AirDrop didn't send",
                                                      subtitle: String(error.localizedDescription.prefix(60)), seconds: 4))
        } else {
            FileLog.write("airdrop", "cancelled")
        }
    }

    nonisolated func sharingService(_ sharingService: NSSharingService, didShareItems items: [Any]) {
        MainActor.assumeIsolated { finish(sent: true) }
    }

    nonisolated func sharingService(_ sharingService: NSSharingService, didFailToShareItems items: [Any], error: any Error) {
        MainActor.assumeIsolated { finish(sent: false, error: error) }
    }
}
