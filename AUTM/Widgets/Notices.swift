import AppKit
import ApplicationServices
import Observation
import SQLite3

/// Live notifications: every notification that shows on this Mac (including iPhone apps through
/// iPhone Mirroring), read two ways: the banners as they appear (Accessibility), and macOS's own
/// notification history (Full Disk Access) for the ones that never showed a banner. Deliveries and
/// rides (Zomato, Swiggy, Uber, Ola, Rapido, Blinkit, Zepto...) become a live activity in the notch
/// with their status, ETA and OTP. Kept in memory only; nothing is saved or sent anywhere.
nonisolated struct Notice: Identifiable, Equatable, Sendable {
    let id: String
    let app: String                    // display name ("Zomato")
    let bundleID: String?
    let title: String
    let subtitle: String
    let body: String
    let date: Date

    var text: String { [title, subtitle, body].filter { !$0.isEmpty }.joined(separator: " · ") }
}

/// A delivery or a ride in progress, built from that app's notifications.
nonisolated struct Trip: Identifiable, Equatable, Sendable {
    enum Kind: Sendable { case delivery, ride }
    var id: String { brand.key }
    let brand: Brand
    var kind: Kind
    var stage: Int                     // 0 placed / booked ... 4 delivered / finished
    var status: String                 // short line: "Out for delivery"
    var eta: Date?
    var otp: String?
    var updated: Date
    var cancelled = false

    var finished: Bool { stage >= 4 || cancelled }
    static let stages: [Kind: [String]] = [
        .delivery: ["Placed", "Preparing", "Picked up", "On the way", "Delivered"],
        .ride: ["Booked", "Driver assigned", "Arriving", "On the trip", "Arrived"],
    ]
}

nonisolated struct Brand: Equatable, Sendable {
    let key: String
    let name: String
    let symbol: String
    let tint: (Double, Double, Double)
    let kind: Trip.Kind

    static func == (a: Brand, b: Brand) -> Bool { a.key == b.key }

    static let known: [Brand] = [
        Brand(key: "zomato", name: "Zomato", symbol: "fork.knife", tint: (0.89, 0.22, 0.27), kind: .delivery),
        Brand(key: "swiggy", name: "Swiggy", symbol: "takeoutbag.and.cup.and.straw.fill", tint: (0.98, 0.49, 0.13), kind: .delivery),
        Brand(key: "instamart", name: "Instamart", symbol: "cart.fill", tint: (0.98, 0.49, 0.13), kind: .delivery),
        Brand(key: "blinkit", name: "Blinkit", symbol: "bolt.fill", tint: (0.97, 0.80, 0.18), kind: .delivery),
        Brand(key: "zepto", name: "Zepto", symbol: "cart.fill", tint: (0.53, 0.25, 0.85), kind: .delivery),
        Brand(key: "bigbasket", name: "bigbasket", symbol: "basket.fill", tint: (0.52, 0.73, 0.18), kind: .delivery),
        Brand(key: "dunzo", name: "Dunzo", symbol: "shippingbox.fill", tint: (0.20, 0.72, 0.42), kind: .delivery),
        Brand(key: "ubereats", name: "Uber Eats", symbol: "fork.knife", tint: (0.20, 0.78, 0.40), kind: .delivery),
        Brand(key: "doordash", name: "DoorDash", symbol: "fork.knife", tint: (0.95, 0.24, 0.16), kind: .delivery),
        Brand(key: "dominos", name: "Domino's", symbol: "fork.knife", tint: (0.0, 0.47, 0.76), kind: .delivery),
        Brand(key: "amazon", name: "Amazon", symbol: "shippingbox.fill", tint: (1.0, 0.6, 0.0), kind: .delivery),
        Brand(key: "flipkart", name: "Flipkart", symbol: "shippingbox.fill", tint: (0.16, 0.45, 0.94), kind: .delivery),
        Brand(key: "uber", name: "Uber", symbol: "car.fill", tint: (0.9, 0.9, 0.9), kind: .ride),
        Brand(key: "ola", name: "Ola", symbol: "car.fill", tint: (0.75, 0.88, 0.2), kind: .ride),
        Brand(key: "rapido", name: "Rapido", symbol: "scooter", tint: (0.98, 0.84, 0.15), kind: .ride),
        Brand(key: "nammayatri", name: "Namma Yatri", symbol: "car.fill", tint: (0.98, 0.84, 0.15), kind: .ride),
        Brand(key: "lyft", name: "Lyft", symbol: "car.fill", tint: (1.0, 0.0, 0.75), kind: .ride),
    ]
}

/// Reads a delivery / ride update out of a notification's words.
nonisolated enum NoticeParser {
    /// Bundle ids that don't carry the brand's name.
    static let aliases: [String: [String]] = ["blinkit": ["grofers"], "uber": ["ubercab"], "nammayatri": ["juspay"],
                                               "dominos": ["dominospizza"], "rapido": ["rapidobike"]]

    static func brand(_ n: Notice) -> Brand? {
        // the app's name words and bundle-id parts say who it is (a part starting with the key:
        // "olacabs" is Ola, "motorola" isn't); the title only counts as a whole word
        let tokens = (n.app.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber })
            + (n.bundleID ?? "").lowercased().split(separator: ".")).map(String.init)
        let source = tokens.joined(separator: " ")
        let words = "\(n.title) \(n.text)".lowercased().replacingOccurrences(of: "'", with: "")
        func named(_ b: Brand) -> Bool {
            let keys = [b.key] + (aliases[b.key] ?? [])
            if tokens.contains(where: { t in keys.contains { t.hasPrefix($0) } }) { return true }
            let name = NSRegularExpression.escapedPattern(for: b.name.lowercased().replacingOccurrences(of: "'", with: ""))
            return words.range(of: "\\b\(name)\\b", options: .regularExpression) != nil
        }
        if source.contains("eats") && source.contains("uber") || words.contains("uber eats") { return Brand.known.first { $0.key == "ubereats" } }
        if let b = Brand.known.first(where: named) { return b }
        // an app we don't know that clearly talks about an order or a parcel: a generic delivery under its
        // own name. Never chat apps: "I'm on the way" from a friend isn't a delivery.
        let chats = ["messages", "whatsapp", "telegram", "slack", "discord", "mail", "gmail", "signal", "teams", "outlook"]
        guard !chats.contains(where: { source.contains($0) }),
              words.range(of: #"\b(order|delivery|package|parcel|shipment)\b"#, options: .regularExpression) != nil,
              lines(words, delivery: true).stage != nil else { return nil }
        return Brand(key: n.app.lowercased(), name: n.app, symbol: "shippingbox.fill", tint: (0.6, 0.7, 0.9), kind: .delivery)
    }

    static func update(_ n: Notice) -> Trip? {
        guard let brand = brand(n) else { return nil }
        let t = n.text.lowercased()
        var (stage, status) = lines(t, delivery: brand.kind == .delivery)
        let cancelled = t.range(of: #"\b(cancel+ed|cancelation|cancellation|refund initiated)\b"#, options: .regularExpression) != nil
        let minutes = eta(t)
        if stage == nil, minutes != nil { stage = brand.kind == .delivery ? 3 : 2 }      // "10 mins away"
        let otp = firstMatch(#"\b(?:otp|pin|code)\b\D{0,8}(\d{4,6})\b"#, in: t)
        guard stage != nil || cancelled || otp != nil else { return nil }
        let line = cancelled ? "Cancelled" : status ?? Trip.stages[brand.kind]![stage ?? 0]
        return Trip(brand: brand, kind: brand.kind, stage: stage ?? 1, status: line,
                    eta: minutes.map { n.date.addingTimeInterval(Double($0) * 60) } ?? clockTime(t, after: n.date),
                    otp: otp, updated: n.date, cancelled: cancelled)
    }

    /// Stage and a short status from the words (later stages checked first: "delivered" beats "order").
    static func lines(_ t: String, delivery: Bool) -> (stage: Int?, status: String?) {
        let table: [(Int, String, String)] = delivery ? [
            (4, #"\b(delivered|has been delivered|enjoy your (meal|order|food)|order complete)"#, "Delivered"),
            (3, #"\b(out for delivery|on (the|its|his|her) way|arriving|nearby|almost there|reached your|at your (door|location)|few (mins|minutes) away|mins? away)"#, "On the way"),
            (2, #"\b(picked up|pick(ed)? up your order|rider|delivery (partner|executive|agent) (is )?assigned|valet|has been dispatched|dispatched|shipped)"#, "Picked up"),
            (1, #"\b(preparing|being prepared|is cooking|packed|packing|accepted)"#, "Preparing"),
            (0, #"\b(order (placed|confirmed|received)|placed successfully|thanks for (your )?order)"#, "Order placed"),
        ] : [
            (4, #"\b(trip (completed|ended|is complete)|ride (completed|ended)|you('ve| have) arrived|reached (your )?destination|rate your (trip|ride|driver))"#, "Arrived"),
            (3, #"\b(trip (has )?started|ride (has )?started|on (your )?trip|enjoy your (ride|trip))"#, "On the trip"),
            (2, #"\b(arriving|has arrived|is here|is waiting|at (the )?pickup|outside|mins? away|reached (the )?pickup)"#, "Driver arriving"),
            (1, #"\b(driver|captain|partner) (is )?(assigned|on (the|their|his|her) way|confirmed)|ride (is )?confirmed|accepted your"#, "Driver assigned"),
            (0, #"\b(looking for|finding|searching for) (a )?(driver|ride|captain)|ride booked|booking confirmed"#, "Booked"),
        ]
        for (stage, pattern, status) in table where t.range(of: pattern, options: .regularExpression) != nil {
            return (stage, status)
        }
        return (nil, nil)
    }

    /// "arriving in 12 mins", "10-15 min", "4 minutes away" -> minutes (the lower bound).
    static func eta(_ t: String) -> Int? {
        if let s = firstMatch(#"(\d{1,3})\s*(?:-|–|to)\s*\d{1,3}\s*(?:mins?|minutes)\b"#, in: t) { return Int(s) }
        return firstMatch(#"(\d{1,3})\s*(?:mins?|minutes)\b"#, in: t).flatMap(Int.init)
    }

    /// "arriving by 7:45 pm" -> that time today (or tomorrow if it's already past).
    static func clockTime(_ t: String, after date: Date) -> Date? {
        guard let s = firstMatch(#"\b(?:by|at|around)\s+(\d{1,2}:\d{2}\s*(?:am|pm)?)"#, in: t) else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        for format in ["h:mm a", "h:mma", "H:mm"] {
            f.dateFormat = format
            if let time = f.date(from: s.uppercased()) {
                let c = Calendar.current.dateComponents([.hour, .minute], from: time)
                var d = Calendar.current.date(bySettingHour: c.hour ?? 0, minute: c.minute ?? 0, second: 0, of: date) ?? date
                if d < date.addingTimeInterval(-600) { d = d.addingTimeInterval(86_400) }
                return d
            }
        }
        return nil
    }

    private static func firstMatch(_ pattern: String, in t: String) -> String? {
        guard let re = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]),
              let m = re.firstMatch(in: t, range: NSRange(t.startIndex..., in: t)), m.numberOfRanges > 1,
              let r = Range(m.range(at: 1), in: t) else { return nil }
        return String(t[r])
    }
}

/// What live notifications show, and from where (Settings › Notifications).
@Observable
final class NoticeSettings {
    static let shared = NoticeSettings()
    var enabled: Bool { didSet { save("enabled", enabled) } }
    var inNotch: Bool { didSet { save("inNotch", inNotch) } }
    var onlyTrips: Bool { didSet { save("onlyTrips", onlyTrips) } }
    var hideContent: Bool { didSet { save("hideContent", hideContent) } }
    var muted: Set<String> { didSet { UserDefaults.standard.set(Array(muted), forKey: "notices.muted") } }

    private init() {
        let d = UserDefaults.standard
        enabled = d.object(forKey: "notices.enabled") as? Bool ?? true
        inNotch = d.object(forKey: "notices.inNotch") as? Bool ?? true
        onlyTrips = d.bool(forKey: "notices.onlyTrips")
        hideContent = d.bool(forKey: "notices.hideContent")
        muted = Set(d.stringArray(forKey: "notices.muted") ?? [])
    }

    private func save(_ key: String, _ v: Any) { UserDefaults.standard.set(v, forKey: "notices." + key) }
}

@Observable
final class NoticeCenter {
    static let shared = NoticeCenter()
    private(set) var notices: [Notice] = []
    private(set) var trips: [Trip] = []
    /// The latest ordinary notification, shown briefly in the closed notch.
    private(set) var flash: Notice?
    private(set) var historyAccess = false
    /// Every app seen this session (for the per-app switches).
    private(set) var apps: Set<String> = []

    @ObservationIgnored private let banners = BannerWatcher()
    @ObservationIgnored private let history = HistoryReader()
    @ObservationIgnored private var flashTask: Task<Void, Never>?
    @ObservationIgnored private var sweeper: Timer?
    private let settings = NoticeSettings.shared

    func start() {
        banners.onNotice = { [weak self] in self?.ingest($0) }
        history.onNotice = { [weak self] in self?.ingest($0) }
        banners.start()
        historyAccess = history.start()
        sweeper = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.sweep() }
        }
        sweeper?.tolerance = 20
    }

    /// Full Disk Access may have been granted since: try the history again.
    func recheckHistory() {
        if !historyAccess { historyAccess = history.start() }
    }

    func ingest(_ n: Notice) {
        guard settings.enabled, !n.app.isEmpty, n.bundleID != Bundle.main.bundleIdentifier else { return }
        apps.insert(n.app)
        guard !settings.muted.contains(n.app) else { return }
        // the banner and the history report the same notification: keep one
        let key = Self.key(n)
        if notices.contains(where: { Self.key($0) == key && abs($0.date.timeIntervalSince(n.date)) < 180 }) { return }
        notices.insert(n, at: 0)
        if notices.count > 60 { notices.removeLast(notices.count - 60) }
        FileLog.write("notices", "\(n.app)")                      // which app only, never what it said

        if var trip = NoticeParser.update(n) {
            if let i = trips.firstIndex(where: { $0.id == trip.id }) {
                let old = trips[i]
                if !trip.cancelled && trip.stage < old.stage && !old.finished { trip.stage = old.stage }   // never go back
                trip.otp = trip.otp ?? (trip.stage < 3 ? old.otp : nil)
                trip.eta = trip.eta ?? (trip.stage == old.stage ? old.eta : nil)
                trips[i] = trip
            } else {
                trips.insert(trip, at: 0)
            }
            trips.sort { $0.updated > $1.updated }
        } else if !settings.onlyTrips {
            flash = n
            flashTask?.cancel()
            flashTask = Task { [weak self] in
                try? await Task.sleep(for: .seconds(6))
                guard !Task.isCancelled else { return }
                self?.flash = nil
            }
        }
    }

    /// The trip worth showing in the closed notch: the newest one still going (or just finished).
    func activeTrip(at now: Date = .now) -> Trip? {
        trips.first { !$0.finished || now.timeIntervalSince($0.updated) < 300 }
    }

    func clear() {
        notices = []
        trips = []
        flash = nil
    }

    func dismiss(_ trip: Trip) { trips.removeAll { $0.id == trip.id } }

    /// Finished trips go 10 minutes later; ones that stopped updating after 3 hours.
    private func sweep() {
        let now = Date.now
        trips.removeAll { now.timeIntervalSince($0.updated) > ($0.finished ? 600 : 10_800) }
        notices.removeAll { now.timeIntervalSince($0.date) > 86_400 }
    }

    private static func key(_ n: Notice) -> String {
        (n.title + "|" + n.body).lowercased().filter { $0.isLetter || $0.isNumber }
    }

    var summary: String {
        if let t = activeTrip() {
            let eta = t.eta.map { " , about \(max(1, Int($0.timeIntervalSinceNow / 60))) min" } ?? ""
            return "\(t.brand.name): \(t.status)\(eta)\(t.otp.map { ". OTP \($0)" } ?? "")"
        }
        guard let n = notices.first else { return "No notifications yet" }
        let said = [n.subtitle, n.body].first { !$0.isEmpty }.map { ", “\($0.prefix(90))”" } ?? ""
        return "Latest from \(n.app): \(n.title)\(said)"
    }
}

// MARK: Banners (Accessibility)

/// Watches Notification Center's banners as they appear. Each banner is an
/// `AXNotificationCenterBanner` group with `title` / `subtitle` / `body` texts and a description
/// that starts with the app's name.
final class BannerWatcher {
    var onNotice: ((Notice) -> Void)?
    private var observer: AXObserver?
    private var pid: pid_t = 0
    private var seen: [String: Date] = [:]
    private var scan: DispatchWorkItem?
    private var launchWatch: NSObjectProtocol?

    func start() {
        attach()
        launchWatch = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didLaunchApplicationNotification, object: nil, queue: .main) { [weak self] note in
            let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
            guard app?.bundleIdentifier == "com.apple.notificationcenterui" else { return }
            MainActor.assumeIsolated { self?.attach() }            // Notification Center restarted
        }
    }

    private func attach() {
        guard AXIsProcessTrusted(),
              let nc = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.notificationcenterui").first,
              nc.processIdentifier != pid else { return }
        if let observer { CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .defaultMode) }
        pid = nc.processIdentifier
        var obs: AXObserver?
        guard AXObserverCreate(pid, { _, _, _, ctx in
            guard let ctx else { return }
            let me = Unmanaged<BannerWatcher>.fromOpaque(ctx).takeUnretainedValue()
            MainActor.assumeIsolated { me.soon() }
        }, &obs) == .success, let obs else { return }
        let app = AXUIElementCreateApplication(pid)
        let me = Unmanaged.passUnretained(self).toOpaque()
        for n in [kAXWindowCreatedNotification, kAXLayoutChangedNotification] {
            AXObserverAddNotification(obs, app, n as CFString, me)
        }
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(obs), .defaultMode)
        observer = obs
        read(emit: false)                                      // what's on screen now isn't new
        FileLog.write("notices", "watching banners")
    }

    /// Notification Center sends a burst of events per banner; read once they settle.
    private func soon() {
        scan?.cancel()
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.read(emit: true) } }
        scan = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15, execute: work)
    }

    private func read(emit: Bool) {
        let app = AXUIElementCreateApplication(pid)
        var found: [Notice] = []
        for window in Self.children(app, kAXWindowsAttribute) { collect(window, into: &found, depth: 0) }
        let fresh = found.filter { seen[$0.id] == nil }
        let now = Date.now
        for n in found { seen[n.id] = now }
        if seen.count > 400 { seen = seen.filter { now.timeIntervalSince($0.value) < 3600 } }
        // a handful at once is banners; many at once is the Notification Center panel being opened
        guard emit, fresh.count <= 3 else { return }
        fresh.reversed().forEach { onNotice?($0) }
    }

    private func collect(_ e: AXUIElement, into out: inout [Notice], depth: Int) {
        guard depth < 8 else { return }
        if Self.string(e, kAXSubroleAttribute) == "AXNotificationCenterBanner" {
            var parts: [String: String] = [:]
            for c in Self.children(e, kAXChildrenAttribute) {
                if let id = Self.string(c, kAXIdentifierAttribute), let v = Self.string(c, kAXValueAttribute) { parts[id] = v }
            }
            let desc = Self.string(e, kAXDescriptionAttribute) ?? ""
            let title = parts["title"] ?? ""
            // the description is "App, title, subtitle, body": the app is what comes before the title
            var app = desc
            if !title.isEmpty, let r = desc.range(of: ", " + title) { app = String(desc[..<r.lowerBound]) }
            else if let comma = desc.firstIndex(of: ",") { app = String(desc[..<comma]) }
            let id = Self.string(e, kAXIdentifierAttribute) ?? desc
            out.append(Notice(id: "b-" + id, app: app, bundleID: nil, title: title, subtitle: parts["subtitle"] ?? "",
                              body: parts["body"] ?? "", date: .now))
            return
        }
        for c in Self.children(e, kAXChildrenAttribute) { collect(c, into: &out, depth: depth + 1) }
    }

    private static func children(_ e: AXUIElement, _ attr: String) -> [AXUIElement] {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, attr as CFString, &v) == .success ? (v as? [AXUIElement] ?? []) : []
    }

    private static func string(_ e: AXUIElement, _ attr: String) -> String? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, attr as CFString, &v) == .success ? v as? String : nil
    }
}

// MARK: History (Full Disk Access)

/// macOS's notification history (`group.com.apple.usernoted/db2/db`): catches what never showed a
/// banner (Focus on, banners off for that app). Needs Full Disk Access; without it this stays off.
final class HistoryReader {
    var onNotice: ((Notice) -> Void)?
    private var lastRecord: Int64 = -1
    private var timer: Timer?

    static var path: String {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Group Containers/group.com.apple.usernoted/db2/db").path
    }

    /// True when the history can be read (Full Disk Access granted).
    func start() -> Bool {
        guard timer == nil else { return true }
        guard let max = query("select coalesce(max(rec_id), 0) from record", { sqlite3_column_int64($0, 0) }).first else {
            return false
        }
        lastRecord = max                                         // only what arrives from now on
        timer = Timer.scheduledTimer(withTimeInterval: 4, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
        timer?.tolerance = 2
        FileLog.write("notices", "reading notification history")
        return true
    }

    private func poll() {
        let sql = """
            select r.rec_id, a.identifier, r.data, r.delivered_date from record r join app a on a.app_id = r.app_id
            where r.rec_id > \(lastRecord) order by r.rec_id limit 20
            """
        let rows: [(Int64, String, Data, Double)] = query(sql) { stmt in
            let id = sqlite3_column_int64(stmt, 0)
            let bundle = sqlite3_column_text(stmt, 1).map { String(cString: $0) } ?? ""
            let n = Int(sqlite3_column_bytes(stmt, 2))
            let data = sqlite3_column_blob(stmt, 2).map { Data(bytes: $0, count: n) } ?? Data()
            return (id, bundle, data, sqlite3_column_double(stmt, 3))
        }
        for (id, bundle, data, delivered) in rows {
            lastRecord = max(lastRecord, id)
            guard let plist = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
                  let req = plist["req"] as? [String: Any] else { continue }
            let date = delivered > 0 ? Date(timeIntervalSinceReferenceDate: delivered) : .now
            guard Date.now.timeIntervalSince(date) < 3600 else { continue }
            onNotice?(Notice(id: "h-\(id)", app: Self.name(of: bundle), bundleID: bundle,
                             title: req["titl"] as? String ?? "", subtitle: req["subt"] as? String ?? "",
                             body: req["body"] as? String ?? "", date: date))
        }
    }

    private func query<T>(_ sql: String, _ row: (OpaquePointer?) -> T) -> [T] {
        var db: OpaquePointer?
        guard sqlite3_open_v2(Self.path, &db, SQLITE_OPEN_READONLY, nil) == SQLITE_OK else {
            sqlite3_close(db)
            return []
        }
        defer { sqlite3_close(db) }
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else { return [] }
        defer { sqlite3_finalize(stmt) }
        var out: [T] = []
        while sqlite3_step(stmt) == SQLITE_ROW { out.append(row(stmt)) }
        return out
    }

    /// "com.zomato.app" -> "Zomato" (the installed app's name, else the most telling part of the id).
    static func name(of bundle: String) -> String {
        if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundle) {
            return FileManager.default.displayName(atPath: url.path).replacingOccurrences(of: ".app", with: "")
        }
        let skip: Set<String> = ["com", "in", "net", "org", "app", "ios", "iphone", "co", "android", "client"]
        return bundle.split(separator: ".").map(String.init).last { !skip.contains($0.lowercased()) }?.capitalized ?? bundle
    }
}

#if DEBUG
/// Sample notifications and what the parser should make of them (`-AUTMNoticeTest YES`; also the
/// hub snapshot's Alerts tab).
enum NoticeSamples {
    static func notice(_ app: String, _ title: String, _ body: String, bundle: String? = nil, ago: Double = 0) -> Notice {
        Notice(id: UUID().uuidString, app: app, bundleID: bundle, title: title, subtitle: "", body: body,
               date: Date.now.addingTimeInterval(-ago))
    }

    /// (notice, expected brand key or nil, stage, eta minutes, otp)
    static let cases: [(Notice, String?, Int?, Int?, String?)] = [
        (notice("Zomato", "Your order is out for delivery", "Ravi is on the way with your order from Paradise Biryani. Arriving in 12 mins"), "zomato", 3, 12, nil),
        (notice("Swiggy", "Order picked up", "Your delivery partner picked up your order. 18-22 mins to go"), "swiggy", 2, 18, nil),
        (notice("Uber", "Your driver is arriving", "Suresh is 3 mins away in a white Dzire KA01AB1234. Share OTP 4821 to start the trip"), "uber", 2, 3, "4821"),
        (notice("Blinkit", "Order delivered", "Enjoy your order!", bundle: "com.grofers.customerapp"), "blinkit", 4, nil, nil),
        (notice("Motorola Ready For", "Connected", "Your phone is on the way to sync in 2 mins"), nil, nil, nil, nil),
        (notice("WhatsApp", "Mom", "I'm on the way, reaching in 10 mins"), nil, nil, nil, nil),
        (notice("Ola", "Ride cancelled", "Your driver cancelled the ride. Book again?"), "ola", nil, nil, nil),
        (notice("Rapido", "Captain assigned", "Your captain Ramesh is on the way. PIN 5521"), "rapido", 1, nil, "5521"),
        (notice("Amazon Shopping", "Out for delivery today", "Your package will arrive by 7:45 PM"), "amazon", 3, nil, nil),
        (notice("Zepto", "Almost there", "Your order is arriving in 6 minutes"), "zepto", 3, 6, nil),
        (notice("Script Editor", "Swiggy test", "Rider is 4 mins away"), "swiggy", 3, 4, nil),
        (notice("Notes", "Shopping list", "Order more milk and eggs"), nil, nil, nil, nil),
    ]

    static func run() -> Bool {
        var ok = true
        for (n, brand, stage, eta, otp) in cases {
            let t = NoticeParser.update(n)
            let gotEta = t?.eta.map { Int(($0.timeIntervalSince(n.date) / 60).rounded()) }
            let pass = t?.brand.key == brand && (stage == nil || t?.stage == stage) && (eta == nil || gotEta == eta)
                && t?.otp == otp && (brand != nil || t == nil)
            ok = ok && pass
            print(pass ? "PASS" : "FAIL", "\(n.app): \(n.title) ->", t.map { "\($0.brand.key) stage \($0.stage) \($0.status) eta \(gotEta.map(String.init) ?? "-") otp \($0.otp ?? "-")\($0.cancelled ? " cancelled" : "")" } ?? "nothing")
        }
        return ok
    }
}
#endif
