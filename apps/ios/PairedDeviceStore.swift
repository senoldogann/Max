import Foundation
import MaxKit
import Security
import os

/// The paired device's Keychain items: base URL, device id and token, as
/// generic passwords under the "Max" service, readable after first unlock
/// and never leaving this device. The mapping and the error handling are
/// pure MaxKit code (`PairedCredentialsStore`); this is the thin adapter,
/// and a Keychain failure throws with its OSStatus instead of looking
/// like no pairing.
enum PairedDeviceStore {

    private static let logger = Logger(
        subsystem: "dev.senoldogan.max", category: "PairedDeviceStore"
    )

    private static let store = PairedCredentialsStore(adapter: KeychainAdapter()) { error in
        logger.error(
            "Keychain \(error.operation.rawValue) failed for \(error.item.rawValue): \(error.status)"
        )
    }

    /// The stored pairing, or nil when this iPhone is not paired.
    static func load() throws -> PairedCredentials? {
        try store.load()
    }

    /// Commits the exchange unless another pairing is already usable.
    static func saveIfUnpaired(_ credentials: PairedCredentials) throws -> Bool {
        try store.saveIfUnpaired(credentials)
    }

    /// Forget only the captured pairing, including its proof key. A
    /// late rejection of an earlier token cannot touch a new pairing.
    @discardableResult
    static func clear(matching credentials: PairedCredentials) throws -> Bool {
        try store.clear(matching: credentials) {
            DeviceProofKeyStore().deleteKey()
        }
    }

    private struct KeychainAdapter: PairedKeychainAdapter {
        func read(item: PairedKeychainItem) throws -> String? {
            var attributes = query(item: item)
            attributes[kSecReturnData as String] = true
            attributes[kSecMatchLimit as String] = kSecMatchLimitOne
            var result: CFTypeRef?
            let status = SecItemCopyMatching(attributes as CFDictionary, &result)
            if status == errSecItemNotFound {
                return nil
            }
            guard status == errSecSuccess, let data = result as? Data else {
                throw PairedKeychainError(operation: .read, item: item, status: status)
            }
            return String(decoding: data, as: UTF8.self)
        }

        func write(item: PairedKeychainItem, value: String) throws {
            let data = Data(value.utf8)
            let update: [String: Any] = [
                kSecValueData as String: data,
                kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
            ]
            let status = SecItemUpdate(query(item: item) as CFDictionary, update as CFDictionary)
            if status == errSecSuccess {
                return
            }
            guard status == errSecItemNotFound else {
                throw PairedKeychainError(operation: .write, item: item, status: status)
            }
            var attributes = query(item: item)
            for (key, value) in update {
                attributes[key] = value
            }
            let addStatus = SecItemAdd(attributes as CFDictionary, nil)
            guard addStatus == errSecSuccess else {
                throw PairedKeychainError(operation: .write, item: item, status: addStatus)
            }
        }

        func delete(item: PairedKeychainItem) throws {
            let status = SecItemDelete(query(item: item) as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else {
                throw PairedKeychainError(operation: .delete, item: item, status: status)
            }
        }

        private func query(item: PairedKeychainItem) -> [String: Any] {
            [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: PairedKeychainItem.service,
                kSecAttrAccount as String: item.account,
            ]
        }
    }
}
