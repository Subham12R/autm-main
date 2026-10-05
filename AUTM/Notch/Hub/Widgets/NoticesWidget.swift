import AppKit
import SwiftUI

/// Alerts tab: deliveries and rides in progress (status steps, ETA, OTP), then recent notifications.
struct NoticesWidget: View {
    let center: NoticeCenter
    private let settings = NoticeSettings.shared

    var body: some View {
        let trips = center.trips
        if trips.isEmpty && center.notices.isEmpty {
            HubEmpty(symbol: "bell.badge", text: settings.enabled
                     ? "Notifications show up here as they arrive. Deliveries and rides get a live tracker"
                     : "Live notifications are off (Settings › Notifications)")
        } else {
            HStack(alignment: .top, spacing: 12) {
                if !trips.isEmpty {
                    VStack(spacing: 8) {
                        ForEach(trips.prefix(2)) { TripCard(trip: $0) { center.dismiss($0) } }
                    }
                    .frame(width: 330)
                }
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("Recent").font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.text)
                        Spacer()
                        if !center.notices.isEmpty {
                            Button("Clear") { center.clear() }.buttonStyle(.plain)
                                .font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
                        }
                    }
                    ScrollView(showsIndicators: false) {
                        VStack(spacing: 4) {
                            ForEach(center.notices.prefix(20)) { NoticeRow(notice: $0, hide: settings.hideContent) }
                        }
                    }
                }
                .padding(10)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .glassCard(radius: 14)
            }
        }
    }
}

private struct TripCard: View {
    let trip: Trip
    let dismiss: (Trip) -> Void

    var body: some View {
        TimelineView(.periodic(from: .now, by: 15)) { ctx in
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    BrandBadge(brand: trip.brand, size: 26)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(trip.brand.name).font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.text)
                        Text(trip.status).font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(trip.cancelled ? Glass.rose : Glass.muted)
                    }
                    Spacer(minLength: 4)
                    if let eta = trip.eta, !trip.finished {
                        let m = max(0, Int(eta.timeIntervalSince(ctx.date) / 60))
                        VStack(alignment: .trailing, spacing: 0) {
                            Text(m == 0 ? "now" : "\(m) min").font(.system(size: 17, weight: .bold).monospacedDigit())
                                .foregroundStyle(Glass.text)
                            Text(eta.formatted(date: .omitted, time: .shortened)).font(.system(size: 10.5))
                                .foregroundStyle(Glass.faint)
                        }
                    }
                    Button { dismiss(trip) } label: {
                        Image(systemName: "xmark").font(.system(size: 9, weight: .bold)).foregroundStyle(Glass.faint)
                    }
                    .buttonStyle(.plain)
                }
                Steps(stage: trip.stage, cancelled: trip.cancelled, tint: trip.brand.color)
                HStack {
                    Text(Trip.stages[trip.kind]![min(4, trip.stage)]).font(.system(size: 10.5, weight: .medium))
                        .foregroundStyle(Glass.faint)
                    Spacer()
                    if let otp = trip.otp, !trip.finished {
                        Text("OTP \(otp)")
                            .font(.system(size: 12, weight: .bold).monospacedDigit())
                            .foregroundStyle(.black)
                            .padding(.horizontal, 8).frame(height: 20)
                            .background(Capsule().fill(trip.brand.color))
                            .textSelection(.enabled)
                    }
                }
            }
            .padding(10)
            .glassCard(radius: 14)
        }
    }
}

/// Five steps, filled up to the current one.
private struct Steps: View {
    let stage: Int
    let cancelled: Bool
    let tint: Color

    var body: some View {
        HStack(spacing: 4) {
            ForEach(0..<5, id: \.self) { i in
                Capsule()
                    .fill(cancelled ? Glass.rose.opacity(0.5) : i <= stage ? tint : .white.opacity(0.14))
                    .frame(height: 5)
            }
        }
        .animation(.spring(response: 0.4, dampingFraction: 0.85), value: stage)
    }
}

private struct NoticeRow: View {
    let notice: Notice
    let hide: Bool

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            AppMark(app: notice.app, bundleID: notice.bundleID, size: 20)
            VStack(alignment: .leading, spacing: 1) {
                HStack {
                    Text(notice.app).font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
                    Spacer()
                    Text(notice.date.formatted(.relative(presentation: .numeric, unitsStyle: .narrow)))
                        .font(.system(size: 10)).foregroundStyle(Glass.faint)
                }
                if !hide {
                    Text(notice.title).font(.system(size: 12, weight: .semibold)).foregroundStyle(Glass.text).lineLimit(1)
                    let rest = [notice.subtitle, notice.body].filter { !$0.isEmpty }.joined(separator: " · ")
                    if !rest.isEmpty {
                        Text(rest).font(.system(size: 11.5)).foregroundStyle(Glass.text.opacity(0.8)).lineLimit(2)
                    }
                }
            }
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 8).fill(.white.opacity(0.04)))
    }
}

/// The closed notch's right wing for notifications: a delivery / ride in progress (its brand and
/// minutes left, or the OTP when the driver is close), or for a few seconds the app that just notified.
struct NoticeWing: View {
    let center: NoticeCenter

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { ctx in
            if let trip = center.activeTrip(at: ctx.date) {
                HStack(spacing: 2) {
                    BrandBadge(brand: trip.brand, size: 14)
                    Group {
                        if trip.finished {
                            Image(systemName: trip.cancelled ? "xmark" : "checkmark").foregroundStyle(trip.brand.color)
                        } else if let otp = trip.otp, trip.kind == .ride, trip.stage >= 2 {
                            Text(otp)
                        } else if let eta = trip.eta {
                            Text("\(max(1, Int(eta.timeIntervalSince(ctx.date) / 60)))m")
                        } else {
                            Image(systemName: "circle.dotted").foregroundStyle(trip.brand.color)
                        }
                    }
                    .font(.system(size: 10, weight: .bold).monospacedDigit())
                    .foregroundStyle(Theme.textPrimary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                }
                .frame(maxWidth: Theme.wing - 18)
                .offset(x: -4)                                      // clear of the notch's rounded corner
                .help("\(trip.brand.name): \(trip.status)")
            } else if let n = center.flash {
                AppMark(app: n.app, bundleID: n.bundleID, size: 18)
                    .overlay(alignment: .topTrailing) { Circle().fill(Glass.rose).frame(width: 5, height: 5).offset(x: 2, y: -1) }
                    .help("\(n.app): \(n.title)")
            }
        }
        .fixedSize()
    }

    static func showing(_ center: NoticeCenter) -> Bool {
        NoticeSettings.shared.inNotch && (center.activeTrip() != nil || center.flash != nil)
    }
}

struct BrandBadge: View {
    let brand: Brand
    let size: CGFloat

    var body: some View {
        Image(systemName: brand.symbol)
            .font(.system(size: size * 0.5, weight: .bold))
            .foregroundStyle(brand.key == "uber" ? Color.black : .white)
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.28, style: .continuous).fill(brand.color))
    }
}

/// The app's icon when it's installed on this Mac (or running), else a bell.
struct AppMark: View {
    let app: String
    let bundleID: String?
    let size: CGFloat

    var body: some View {
        if let icon = Self.icon(app: app, bundleID: bundleID) {
            Image(nsImage: icon).resizable().frame(width: size, height: size)
        } else if let brand = Brand.known.first(where: { app.lowercased().replacingOccurrences(of: " ", with: "").hasPrefix($0.key) }) {
            BrandBadge(brand: brand, size: size)
        } else {
            Image(systemName: "bell.fill").font(.system(size: size * 0.5)).foregroundStyle(Glass.muted)
                .frame(width: size, height: size)
                .background(RoundedRectangle(cornerRadius: size * 0.28).fill(.white.opacity(0.1)))
        }
    }

    @MainActor private static var cache: [String: NSImage?] = [:]

    private static func icon(app: String, bundleID: String?) -> NSImage? {
        let key = bundleID ?? app
        if let hit = cache[key] { return hit }
        var url = bundleID.flatMap { NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) }
        if url == nil {
            url = NSWorkspace.shared.runningApplications.first { $0.localizedName == app }?.bundleURL
                ?? ["/Applications/\(app).app", "/System/Applications/\(app).app", "/System/Applications/Utilities/\(app).app"]
                    .map(URL.init(fileURLWithPath:)).first { FileManager.default.fileExists(atPath: $0.path) }
        }
        let image = url.map { NSWorkspace.shared.icon(forFile: $0.path) }
        cache[key] = image
        return image
    }
}

extension Brand {
    var color: Color { Color(red: tint.0, green: tint.1, blue: tint.2) }
}
