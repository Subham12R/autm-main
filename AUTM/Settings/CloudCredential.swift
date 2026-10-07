import Foundation
import LocalAuthentication
import Security

/// Claude Code's cloud sign-in (used for your plan limits in Usage), held in Autm's own Keychain item.
///
/// Before: Autm read Claude Code's "Claude Code-credentials" item on every refresh, so macOS asked
/// whenever it felt like it and the token passed through Autm each time. Now:
///   - the first time, Touch ID (or your Mac password when Touch ID isn't available) is asked once; only
///     then is Claude Code's item read and its token copied into Autm's own item
///     (service "Autm", account "claude.cloud", this device only, readable only by Autm without asking)
///   - later launches read Autm's item silently: no prompt
///   - when the token has expired (its own expiry) or the server says it's revoked (401), Autm's copy
///     is deleted and the next use asks for Touch ID again
/// The token never goes to disk outside the Keychain and is never logged.
///
/// Why not an item that needs Touch ID on every read: such an item can't be read silently on a later
/// launch (biometric reuse lasts at most five minutes), so it would prompt on every Usage refresh.
nonisolated enum CloudCredential {
    struct Token: Codable, Equatable {
        var accessToken: String
        var expiresAt: Double?           // ms since 1970, as Claude Code stores it
        var plan: String?

        func expired(now: Date = .now) -> Bool {
            guard let e = expiresAt else { return false }
            return now.timeIntervalSince1970 * 1000 >= e - 60_000          // a minute's margin
        }
    }

    static let account = "claude.cloud"
    static let service = "Autm"

    /// Overridable for tests: who approves the import, and where the token comes from.
    nonisolated(unsafe) static var authenticate: (String) async -> Bool = { reason in await biometrics(reason) }
    nonisolated(unsafe) static var source: () -> Token? = { claudeCode() }
    nonisolated(unsafe) static var store: Store = KeychainStore(service: service)

    /// The token to use: Autm's copy silently, or (first time / expired / revoked) one Touch ID, then a copy.
    static func token() async -> Token? {
        if let t = store.read(account), !t.expired() { return t }
        store.delete(account)
        guard await authenticate("use your Claude sign-in to show your plan limits") else { return nil }
        guard let fresh = source(), !fresh.expired() else { return nil }
        store.write(account, fresh)
        return fresh
    }

    /// The server said no (401/403): forget Autm's copy; the next use asks again.
    static func revoked() {
        store.delete(account)
    }

    static var hasCopy: Bool { store.read(account) != nil }

    // MARK: Touch ID

    static func biometrics(_ reason: String) async -> Bool {
        let ctx = LAContext()
        ctx.localizedFallbackTitle = "Use Password"
        var err: NSError?
        // Touch ID when the Mac has it; the login password otherwise (a Mac mini without the keyboard)
        let policy: LAPolicy = ctx.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &err)
            ? .deviceOwnerAuthenticationWithBiometrics : .deviceOwnerAuthentication
        do {
            return try await ctx.evaluatePolicy(policy, localizedReason: reason)
        } catch {
            return false
        }
    }

    // MARK: Claude Code's own item

    static func claudeCode() -> Token? {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: "Claude Code-credentials",
                                    kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data,
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let oauth = json["claudeAiOauth"] as? [String: Any], let access = oauth["accessToken"] as? String
        else { return nil }
        return Token(accessToken: access, expiresAt: (oauth["expiresAt"] as? NSNumber)?.doubleValue,
                     plan: (oauth["subscriptionType"] as? String)?.capitalized)
    }
}

protocol Store {
    func read(_ account: String) -> CloudCredential.Token?
    func write(_ account: String, _ token: CloudCredential.Token)
    func delete(_ account: String)
}

/// A generic-password item, this device only, created by Autm (so Autm reads it without asking).
nonisolated struct KeychainStore: Store {
    let service: String

    private func base(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    func read(_ account: String) -> CloudCredential.Token? {
        var q = base(account)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return try? JSONDecoder().decode(CloudCredential.Token.self, from: data)
    }

    func write(_ account: String, _ token: CloudCredential.Token) {
        SecItemDelete(base(account) as CFDictionary)
        guard let data = try? JSONEncoder().encode(token) else { return }
        var add = base(account)
        add[kSecValueData as String] = data
        add[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        add[kSecAttrLabel as String] = "Autm: Claude sign-in (copied with Touch ID)"
        SecItemAdd(add as CFDictionary, nil)
    }

    func delete(_ account: String) {
        SecItemDelete(base(account) as CFDictionary)
    }
}
