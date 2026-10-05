import AppKit
import ApplicationServices
import SwiftUI

/// Settings › Notifications: live notifications in the notch, where they're read from, and which apps.
struct NotificationsPage: View {
    @Bindable private var s = NoticeSettings.shared
    private let center = NoticeCenter.shared

    var body: some View {
        GlassSection(title: "Live notifications", footer: "Deliveries and rides (Zomato, Swiggy, Blinkit, Zepto, Uber, Ola, Rapido and more) become a live tracker in the notch: status, minutes left, and the OTP. iPhone apps count too, through iPhone Mirroring. Kept in memory only; nothing is saved or sent.") {
            GlassRow(title: "Live notifications", detail: "Read notifications as they arrive", symbol: "bell.badge.fill") {
                Toggle("", isOn: $s.enabled).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Show in the closed notch", detail: "The tracker, or the app that just notified", symbol: "rectangle.topthird.inset.filled") {
                Toggle("", isOn: $s.inNotch).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Only deliveries and rides", detail: "Other apps' notifications are left alone", symbol: "shippingbox.fill") {
                Toggle("", isOn: $s.onlyTrips).toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Hide what they say", detail: "The Alerts tab lists apps, not their messages", symbol: "eye.slash.fill") {
                Toggle("", isOn: $s.hideContent).toggleStyle(GlassToggleStyle())
            }
        }

        GlassSection(title: "Sources", footer: "Banners are read with Accessibility as they show. The history (macOS's own list of notifications) also catches the ones that never showed a banner, like during Focus; macOS keeps it behind Full Disk Access.") {
            GlassRow(title: "Banners", detail: AXIsProcessTrusted() ? "Reading banners as they appear" : "Needs Accessibility",
                     symbol: "rectangle.on.rectangle") {
                Status(ok: AXIsProcessTrusted())
            }
            RowDivider()
            GlassRow(title: "Notification history",
                     detail: center.historyAccess ? "Reading macOS's notification list" : "Allow Full Disk Access for Autm, then Check again",
                     symbol: "clock.arrow.circlepath") {
                if center.historyAccess {
                    Status(ok: true)
                } else {
                    HStack(spacing: 6) {
                        Button("Open Settings") {
                            NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!)
                        }
                        Button("Check again") { center.recheckHistory() }
                    }
                    .buttonStyle(.rich(.zinc, size: .small))
                }
            }
        }

        let apps = (center.apps.union(s.muted)).sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending }
        GlassSection(title: "Apps", footer: apps.isEmpty ? "Apps show up here once they've sent a notification." : "Turn an app off to ignore its notifications.") {
            if apps.isEmpty {
                GlassRow(title: "None yet", symbol: "app.dashed")
            }
            ForEach(Array(apps.enumerated()), id: \.element) { i, app in
                if i > 0 { RowDivider() }
                HStack(spacing: 12) {
                    AppMark(app: app, bundleID: nil, size: 20)
                    Text(app).font(.system(size: 13.5, weight: .medium)).foregroundStyle(Glass.text)
                    Spacer()
                    Toggle("", isOn: Binding(get: { !s.muted.contains(app) },
                                             set: { on in if on { s.muted.remove(app) } else { s.muted.insert(app) } }))
                        .toggleStyle(GlassToggleStyle())
                }
                .padding(.horizontal, 16).frame(minHeight: 46)
            }
        }
    }

    private struct Status: View {
        let ok: Bool
        var body: some View {
            Text(ok ? "On" : "Off")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(ok ? Glass.accent : Glass.faint)
        }
    }
}
