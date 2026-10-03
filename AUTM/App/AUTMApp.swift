import SwiftUI

@main
struct AUTMApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        Settings { EmptyView() }   // no main window; real settings open from the menu bar (SettingsWindow)
    }
}