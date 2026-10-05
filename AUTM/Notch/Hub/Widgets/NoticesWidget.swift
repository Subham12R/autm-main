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
    @State private var hovering = false
    @State private var replying = false
    @State private var draft = ""
    @State private var sent: String?
    @State private var failed = false
    @FocusState private var focused: Bool

    private var canReply: Bool { notice.bundleID == "com.apple.MobileSMS" && !hide }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 8) {
                AppMark(app: notice.app, bundleID: notice.bundleID, size: 20)
                VStack(alignment: .leading, spacing: 1) {
                    HStack {
                        Text(notice.app).font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.muted)
                        Spacer()
                        if canReply && (hovering || replying) && sent == nil {
                            Button(replying ? "Cancel" : "Reply") { replying.toggle(); focused = replying }
                                .buttonStyle(.plain)
                                .font(.system(size: 10.5, weight: .bold))
                                .foregroundStyle(Color(red: 0.3, green: 0.6, blue: 1.0))
                        } else {
                            Text(notice.date.formatted(.relative(presentation: .numeric, unitsStyle: .narrow)))
                                .font(.system(size: 10)).foregroundStyle(Glass.faint)
                        }
                    }
                    if !hide {
                        Text(notice.title).font(.system(size: 12, weight: .semibold)).foregroundStyle(Glass.text).lineLimit(1)
                        let rest = [notice.subtitle, notice.body].filter { !$0.isEmpty }.joined(separator: " · ")
                        if !rest.isEmpty {
                            Text(rest).font(.system(size: 11.5)).foregroundStyle(Glass.text.opacity(0.8)).lineLimit(2)
                        }
                        if let sent {
                            Text("You: \(sent)").font(.system(size: 11.5, weight: .medium))
                                .foregroundStyle(Color(red: 0.3, green: 0.6, blue: 1.0)).lineLimit(2)
                        }
                    }
                }
            }
            if replying {
                HStack(spacing: 6) {
                    TextField("iMessage…", text: $draft)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12.5))
                        .focused($focused)
                        .onSubmit(send)
                        .padding(.horizontal, 12).frame(height: 30)
                        .background(Capsule().fill(.white.opacity(0.1)))
                    Button(action: send) {
                        Image(systemName: "paperplane.fill").font(.system(size: 11, weight: .bold)).foregroundStyle(.white)
                            .frame(width: 30, height: 30)
                            .background(Circle().fill(Color(red: 0.2, green: 0.5, blue: 1.0)))
                    }
                    .buttonStyle(PressableStyle()).disabled(draft.trimmingCharacters(in: .whitespaces).isEmpty)
                    Button { focused = true; NSApp.orderFrontCharacterPalette(nil) } label: {
                        Image(systemName: "face.smiling").font(.system(size: 13, weight: .semibold)).foregroundStyle(.white)
                            .frame(width: 30, height: 30).background(Circle().fill(.white.opacity(0.1)))
                    }
                    .buttonStyle(PressableStyle()).help("Emoji")
                }
                .transition(.opacity.combined(with: .move(edge: .top)))
                if failed {
                    Text("Messages didn't send it. Open Messages to reply").font(.system(size: 10.5)).foregroundStyle(Glass.rose)
                }
            }
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 8).fill(.white.opacity(hovering ? 0.07 : 0.04)))
        .onHover { hovering = $0 }
        .animation(.spring(response: 0.3, dampingFraction: 0.85), value: replying)
    }

    private func send() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let to = notice.title
        Task {
            if await MessagesReply.send(text, to: to) {
                sent = text
                draft = ""
                replying = false
                failed = false
            } else {
                failed = true
            }
        }
    }
}

/// Replies through Messages: to the person (or group) the notification came from, by the name
/// Messages shows for them.
enum MessagesReply {
    static func send(_ text: String, to name: String) async -> Bool {
        func q(_ s: String) -> String { "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\"" }
        let script = """
        tell application "Messages"
            set target to missing value
            repeat with c in chats
                try
                    if name of c is \(q(name)) then set target to c
                end try
                if target is missing value then
                    try
                        repeat with p in participants of c
                            if (full name of p is \(q(name))) or (name of p is \(q(name))) then
                                if (count of participants of c) is 1 then set target to c
                            end if
                        end repeat
                    end try
                end if
                if target is not missing value then exit repeat
            end repeat
            if target is missing value then return "no"
            send \(q(text)) to target
            return "ok"
        end tell
        """
        return await withCheckedContinuation { cont in
            DispatchQueue.global(qos: .userInitiated).async {
                var error: NSDictionary?
                let r = NSAppleScript(source: script)?.executeAndReturnError(&error)
                cont.resume(returning: error == nil && r?.stringValue == "ok")
            }
        }
    }
}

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
