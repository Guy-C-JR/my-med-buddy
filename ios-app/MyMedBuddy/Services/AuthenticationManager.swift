/*
 AuthenticationManager
 Lightweight local authentication/session manager for development.
*/

import Foundation
import LocalAuthentication
import Security
#if canImport(AuthenticationServices)
import AuthenticationServices
#endif

struct AuthenticatedUser: Codable, Equatable {
    let id: UUID
    var displayName: String
    var email: String
}

private struct StoredAppleProfile: Codable {
    var appleUserID: String
    var displayName: String
    var email: String
}

@MainActor
final class AuthenticationManager: ObservableObject {
    @Published var isAuthenticated = false
    @Published var currentUser: AuthenticatedUser?
    @Published var authError: String?

    private let userDefaults: UserDefaults
    private let userKey = "auth.currentUser"
    private let appleProfilePrefix = "auth.appleProfile."
    private let simulatorTokenKey = "auth.simulatorToken"
    private let keychainService = "com.mymedbuddy.session"
    private let tokenAccount = "token"

    init(userDefaults: UserDefaults = .standard) {
        self.userDefaults = userDefaults
        restoreSessionIfAvailable()
    }

    func signInDemo(displayName: String = "Developer", email: String = "developer@mymedbuddy.local") {
        let token = UUID().uuidString
        let user = AuthenticatedUser(id: UUID(), displayName: displayName, email: email)

        do {
            try establishSession(token: token, user: user)
        } catch {
            authError = error.localizedDescription
            isAuthenticated = false
            currentUser = nil
        }
    }

    func signInWithApple(appleUserID: String, displayName: String?, email: String?) {
        let restoredProfile = restoreAppleProfile(for: appleUserID)
        let resolvedDisplayName = normalizedDisplayName(
            preferred: displayName,
            fallback: restoredProfile?.displayName
        )
        let resolvedEmail = normalizedEmail(
            preferred: email,
            fallback: restoredProfile?.email,
            appleUserID: appleUserID
        )
        let appleSessionID = ["apple", appleUserID].joined(separator: ".")
        let user = AuthenticatedUser(
            id: UUID(),
            displayName: resolvedDisplayName,
            email: resolvedEmail
        )

        do {
            try establishSession(token: appleSessionID, user: user)
            storeAppleProfile(
                StoredAppleProfile(
                    appleUserID: appleUserID,
                    displayName: resolvedDisplayName,
                    email: resolvedEmail
                )
            )
        } catch {
            authError = error.localizedDescription
            isAuthenticated = false
            currentUser = nil
        }
    }

    func signOut() {
        do {
            try deleteToken()
        } catch {
            authError = error.localizedDescription
        }
        userDefaults.removeObject(forKey: userKey)
        isAuthenticated = false
        currentUser = nil
    }

    func restoreSessionIfAvailable() {
        guard let token = try? readToken(), !token.isEmpty else {
            isAuthenticated = false
            currentUser = nil
            return
        }

        if let data = userDefaults.data(forKey: userKey),
           let user = try? JSONDecoder().decode(AuthenticatedUser.self, from: data) {
            currentUser = user
            isAuthenticated = true
            return
        }

        isAuthenticated = false
        currentUser = nil
    }

    func authenticateWithBiometrics(reason: String = "Authenticate to access My Med Buddy") async -> Bool {
        let context = LAContext()
        context.localizedCancelTitle = "Cancel"

        var authErrorRef: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &authErrorRef) else {
            if let authErrorRef {
                authError = authErrorRef.localizedDescription
            } else {
                authError = "Biometric authentication is unavailable on this device."
            }
            return false
        }

        do {
            let success = try await evaluateBiometricPolicy(context: context, reason: reason)
            authError = success ? nil : "Authentication was not completed."
            return success
        } catch {
            authError = error.localizedDescription
            return false
        }
    }

    private func evaluateBiometricPolicy(context: LAContext, reason: String) async throws -> Bool {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Bool, Error>) in
            context.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason: reason) { success, error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume(returning: success)
                }
            }
        }
    }

    private func storeToken(_ token: String) throws {
        #if targetEnvironment(simulator)
        // Simulator environments can intermittently reject keychain writes.
        // Keep a local fallback so auth flow remains usable in development.
        userDefaults.set(token, forKey: simulatorTokenKey)
        do {
            try storeTokenInKeychain(token)
        } catch {
            // Keep simulator flow unblocked even if keychain is unavailable.
        }
        #else
        try storeTokenInKeychain(token)
        #endif
    }

    private func storeTokenInKeychain(_ token: String) throws {
        try deleteToken()

        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: tokenAccount,
            kSecValueData as String: Data(token.utf8)
        ]

        let status = SecItemAdd(query as CFDictionary, nil)
        guard status == errSecSuccess else {
            throw KeychainError.unhandled(status)
        }
    }

    private func readToken() throws -> String {
        #if targetEnvironment(simulator)
        if let fallbackToken = userDefaults.string(forKey: simulatorTokenKey), !fallbackToken.isEmpty {
            return fallbackToken
        }
        #endif

        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: tokenAccount,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]

        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)

        guard status == errSecSuccess else {
            if status == errSecItemNotFound {
                throw KeychainError.notFound
            }
            throw KeychainError.unhandled(status)
        }

        guard let data = item as? Data, let token = String(data: data, encoding: .utf8) else {
            throw KeychainError.unreadableData
        }
        return token
    }

    private func deleteToken() throws {
        #if targetEnvironment(simulator)
        userDefaults.removeObject(forKey: simulatorTokenKey)
        #endif

        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: tokenAccount
        ]

        let status = SecItemDelete(query as CFDictionary)
        #if targetEnvironment(simulator)
        guard status == errSecSuccess || status == errSecItemNotFound || status == errSecMissingEntitlement else {
            throw KeychainError.unhandled(status)
        }
        #else
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw KeychainError.unhandled(status)
        }
        #endif
    }

    private func establishSession(token: String, user: AuthenticatedUser) throws {
        try storeToken(token)
        if let data = try? JSONEncoder().encode(user) {
            userDefaults.set(data, forKey: userKey)
        }
        currentUser = user
        isAuthenticated = true
        authError = nil
    }

    private func normalizedDisplayName(preferred: String?, fallback: String?) -> String {
        let preferredTrimmed = preferred?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !preferredTrimmed.isEmpty {
            return preferredTrimmed
        }

        let fallbackTrimmed = fallback?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !fallbackTrimmed.isEmpty {
            return fallbackTrimmed
        }

        return "My Med Buddy User"
    }

    private func normalizedEmail(preferred: String?, fallback: String?, appleUserID: String) -> String {
        let preferredTrimmed = preferred?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !preferredTrimmed.isEmpty {
            return preferredTrimmed
        }

        let fallbackTrimmed = fallback?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !fallbackTrimmed.isEmpty {
            return fallbackTrimmed
        }

        let prefix = String(appleUserID.prefix(10))
        return "\(prefix)@private.appleid"
    }

    private func appleProfileKey(for appleUserID: String) -> String {
        "\(appleProfilePrefix)\(appleUserID)"
    }

    private func storeAppleProfile(_ profile: StoredAppleProfile) {
        guard let data = try? JSONEncoder().encode(profile) else { return }
        userDefaults.set(data, forKey: appleProfileKey(for: profile.appleUserID))
    }

    private func restoreAppleProfile(for appleUserID: String) -> StoredAppleProfile? {
        guard let data = userDefaults.data(forKey: appleProfileKey(for: appleUserID)),
              let profile = try? JSONDecoder().decode(StoredAppleProfile.self, from: data) else {
            return nil
        }
        return profile
    }

    private enum KeychainError: LocalizedError {
        case notFound
        case unreadableData
        case unhandled(OSStatus)

        var errorDescription: String? {
            switch self {
            case .notFound:
                return "No session token found."
            case .unreadableData:
                return "Session token data is invalid."
            case .unhandled(let status):
                return "Keychain error (\(status))."
            }
        }
    }
}
