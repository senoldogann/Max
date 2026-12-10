import Foundation
import MaxKit
import Security

/// The paired device's Keychain items: base URL, device id and token, as
/// generic passwords under the "Max" service, readable after first unlock
/// and never leaving this device. The mapping to items is pure MaxKit code
/// (`pairedKeychainValues` / `pairedCredentials`); this is the thin adapter.
enum PairedDeviceStore {

    /// The stored pairing, or nil when this iPhone is not paired.
    static func load() -> PairedCredentials? {
        let values = PairedKeychainItem.allCases.compactMap { item -> PairedKeychainValue? in
            guard let value = read(item: item) else { return nil }
            return PairedKeychainValue(item: item, value: value)
        }
        return pairedCredentials(from: values)
    }

    /// Stores the pairing, replacing any earlier one.
    static func save(_ credentials: PairedCredentials) {
        for entry in pairedKeychainValues(for: credentials) {
            write(item: entry.item, value: entry.value)
        }
    }

    /// Removes every pairing item, after unpairing or a denied pairing.
    static func clear() {
        for item in PairedKeychainItem.allCases {
            _ = SecItemDelete(query(item: item) as CFDictionary)
        }
    }

    private static func query(item: PairedKeychainItem) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: PairedKeychainItem.service,
            kSecAttrAccount as String: item.account,
        ]
    }

    private static func read(item: PairedKeychainItem) -> String? {
        var attributes = query(item: item)
        attributes[kSecReturnData as String] = true
        attributes[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        guard SecItemCopyMatching(attributes as CFDictionary, &result) == errSecSuccess,
            let data = result as? Data
        else { return nil }
        return String(decoding: data, as: UTF8.self)
    }

    private static func write(item: PairedKeychainItem, value: String) {
        let data = Data(value.utf8)
        let update: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let status = SecItemUpdate(query(item: item) as CFDictionary, update as CFDictionary)
        guard status == errSecItemNotFound else { return }
        var attributes = query(item: item)
        for (key, value) in update {
            attributes[key] = value
        }
        _ = SecItemAdd(attributes as CFDictionary, nil)
    }
}
