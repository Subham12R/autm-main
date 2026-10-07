// Item 7 check: swiftc -parse-as-library AUTM/Settings/CloudCredential.swift scripts/tests/cloud_credential_test.swift \
//   -o build/cloud_credential_test && build/cloud_credential_test
// Touch ID is replaced by a counter (it can't be pressed from a script); the Keychain part uses a throwaway
// service name and deletes its item at the end. Autm's real item ("Autm" / "claude.cloud") is never touched.
import Foundation

final class Memory: Store {
    var items: [String: CloudCredential.Token] = [:]
    func read(_ a: String) -> CloudCredential.Token? { items[a] }
    func write(_ a: String, _ t: CloudCredential.Token) { items[a] = t }
    func delete(_ a: String) { items[a] = nil }
}

@main struct Main {
    static func check(_ ok: Bool, _ what: String) {
        print(ok ? "ok   " : "FAIL ", what)
        if !ok { exit(1) }
    }

    static func main() async {
        var prompts = 0
        var allow = true
        let later = Date.now.timeIntervalSince1970 * 1000 + 3_600_000
        var source = CloudCredential.Token(accessToken: "tok-1", expiresAt: later, plan: "Max")
        let mem = Memory()
        CloudCredential.store = mem
        CloudCredential.authenticate = { _ in prompts += 1; return allow }
        CloudCredential.source = { source }

        check(await CloudCredential.token()?.accessToken == "tok-1" && prompts == 1, "first use: Touch ID once, then copied")
        check(await CloudCredential.token()?.accessToken == "tok-1" && prompts == 1, "next launch: silent, no prompt")
        mem.items["claude.cloud"]?.expiresAt = Date.now.timeIntervalSince1970 * 1000 - 1
        source = .init(accessToken: "tok-2", expiresAt: later, plan: "Max")
        check(await CloudCredential.token()?.accessToken == "tok-2" && prompts == 2, "expired: asked again, new token")
        CloudCredential.revoked()
        source = .init(accessToken: "tok-3", expiresAt: later, plan: "Max")
        check(await CloudCredential.token()?.accessToken == "tok-3" && prompts == 3, "revoked (401): asked again")
        CloudCredential.revoked()
        allow = false
        check(await CloudCredential.token() == nil && !CloudCredential.hasCopy, "Touch ID declined: nothing read or kept")

        // the real Keychain, under a throwaway service
        let svc = "Autm-test-\(UUID().uuidString.prefix(8))"
        let kc = KeychainStore(service: svc)
        kc.write("claude.cloud", .init(accessToken: "secret-xyz", expiresAt: later, plan: "Pro"))
        check(kc.read("claude.cloud")?.accessToken == "secret-xyz", "Keychain: stored and read back")
        kc.delete("claude.cloud")
        check(kc.read("claude.cloud") == nil, "Keychain: deleted")
    }
}
