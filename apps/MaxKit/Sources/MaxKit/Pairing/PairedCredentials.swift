import Foundation

/// What a paired iPhone keeps in the Keychain: where maxd is, which device
/// this is, and its token. The token is never logged.
public struct PairedCredentials: Equatable, Sendable {
    public var baseURL: URL
    public var deviceID: Int
    public var token: String

    public init(baseURL: URL, deviceID: Int, token: String) {
        self.baseURL = baseURL
        self.deviceID = deviceID
        self.token = token
    }
}

/// One Keychain item of the pairing, under the "Max" service.
public enum PairedKeychainItem: String, CaseIterable, Sendable {
    case baseURL = "paired-base-url"
    case deviceID = "paired-device-id"
    case token = "paired-token"

    /// The `kSecAttrAccount` value for this item.
    public var account: String { rawValue }

    /// The Keychain service every pairing item is stored under.
    public static let service = "Max"
}

/// One account/value pair to write to, or read back from, the Keychain.
public struct PairedKeychainValue: Equatable, Sendable {
    public var item: PairedKeychainItem
    public var value: String

    public init(item: PairedKeychainItem, value: String) {
        self.item = item
        self.value = value
    }
}

/// The Keychain items for these credentials, in a stable order. Pure, so
/// the mapping is tested without touching the real Keychain.
public func pairedKeychainValues(
    for credentials: PairedCredentials
) -> [PairedKeychainValue] {
    [
        PairedKeychainValue(item: .baseURL, value: credentials.baseURL.absoluteString),
        PairedKeychainValue(item: .deviceID, value: String(credentials.deviceID)),
        PairedKeychainValue(item: .token, value: credentials.token),
    ]
}

/// The credentials stored in these Keychain values, or nil when any item is
/// missing or malformed. A stored base URL must still be an https
/// `*.ts.net` URL; anything else is treated as unpaired.
public func pairedCredentials(
    from values: [PairedKeychainValue]
) -> PairedCredentials? {
    func value(for item: PairedKeychainItem) -> String? {
        values.first(where: { $0.item == item })?.value
    }
    guard let urlText = value(for: .baseURL),
        let baseURL = tailnetBaseURL(urlText),
        let deviceIDText = value(for: .deviceID),
        let deviceID = Int(deviceIDText),
        let token = value(for: .token),
        !token.isEmpty
    else { return nil }
    return PairedCredentials(baseURL: baseURL, deviceID: deviceID, token: token)
}
