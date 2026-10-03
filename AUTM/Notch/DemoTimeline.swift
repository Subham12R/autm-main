#if DEBUG
import Foundation

/// Plays the full task lifecycle on a loop. Launch with `-AUTMDemo YES`.
@MainActor
enum DemoTimeline {
    static var isEnabled: Bool { UserDefaults.standard.bool(forKey: "AUTMDemo") }

    static func run(_ feed: TaskFeed) async {
        func wait(_ s: Double) async { try? await Task.sleep(for: .seconds(s)) }

        while !Task.isCancelled {
            await wait(2)
            feed.started(label: "Open Safari", bundleID: "com.apple.Safari", activity: "Launching Safari")
            await wait(4)
            feed.progress(activity: "Reading the page")
            await wait(3)
            feed.progress(activity: "Typing notes", bundleID: "com.apple.TextEdit")
            await wait(4)
            feed.progress(activity: "Clicking Save")
            await wait(2)
            feed.finished(ok: true, summary: "Saved notes.txt")

            await wait(5)
            feed.started(label: "Send report", bundleID: "com.apple.mail", activity: "Opening a new message")
            await wait(4)
            feed.finished(ok: false, summary: "No account is set up in Mail")
            await wait(6)
        }
    }
}
#endif
