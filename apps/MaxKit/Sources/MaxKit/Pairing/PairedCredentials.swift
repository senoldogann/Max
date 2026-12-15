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

/// A Keychain operation that failed, with the OSStatus the system
/// returned. Surfaced instead of swallowed, so a pairing that cannot be
/// read or stored says why instead of looking like no pairing at all.
public struct PairedKeychainError: Error, Equatable, Sendable {
    public enum Operation: String, Equatable, Sendable {
        case read
        case write
        case delete
    }

    public var operation: Operation
    public var item: PairedKeychainItem
    /// The `OSStatus` the Keychain returned.
    public var status: Int32

    public init(operation: Operation, item: PairedKeychainItem, status: Int32) {
        self.operation = operation
        self.item = item
        self.status = status
    }
}

extension PairedKeychainError: LocalizedError {
    public var errorDescription: String? {
        let code = String(status)
        switch operation {
        case .read:
            return String(
                localized: "The pairing could not be read from the Keychain (error \(code)).", table: "Pairing",
                bundle: .module
            )
        case .write:
            return String(
                localized: "The pairing could not be saved to the Keychain (error \(code)).", table: "Pairing",
                bundle: .module
            )
        case .delete:
            return String(
                localized: "The pairing could not be removed from the Keychain (error \(code)).", table: "Pairing",
                bundle: .module
            )
        }
    }
}

/// The Keychain itself, behind a seam a test can fake: one generic-password
/// item at a time. A missing item reads as nil; every other failure throws
/// `PairedKeychainError` with its OSStatus.
public protocol PairedKeychainAdapter: Sendable {
    func read(item: PairedKeychainItem) throws -> String?
    func write(item: PairedKeychainItem, value: String) throws
    func delete(item: PairedKeychainItem) throws
}

/// The paired credentials over a Keychain adapter. A failure is logged
/// once per store, then thrown to the caller every time: the log stays
/// readable and the screen still hears about it.
public final class PairedCredentialsStore: @unchecked Sendable {
    private let adapter: PairedKeychainAdapter
    private let log: (PairedKeychainError) -> Void
    private let lock = NSLock()
    private var hasLogged = false

    public init(adapter: PairedKeychainAdapter, log: @escaping (PairedKeychainError) -> Void) {
        self.adapter = adapter
        self.log = log
    }

    /// The stored pairing, or nil when this device is not paired.
    public func load() throws -> PairedCredentials? {
        try serially { try readCredentials() }
    }

    /// The token is the commit marker. Invalidate the old tuple before
    /// writing any new fields, and publish the token after both succeeded.
    func save(_ credentials: PairedCredentials) throws {
        try serially { try writeCredentials(credentials) }
    }

    /// The pairing screen may be completing an older exchange. It can
    /// replace incomplete items, never another usable pairing.
    public func saveIfUnpaired(_ credentials: PairedCredentials) throws -> Bool {
        try serially {
            guard try readCredentials() == nil else { return false }
            try writeCredentials(credentials)
            return true
        }
    }

    private func writeCredentials(_ credentials: PairedCredentials) throws {
        try adapter.delete(item: .token)
        try adapter.write(item: .baseURL, value: credentials.baseURL.absoluteString)
        try adapter.write(item: .deviceID, value: String(credentials.deviceID))
        try adapter.write(item: .token, value: credentials.token)
    }

    func clear() throws {
        try serially { try removeCredentials(tokenRemoved: {}) }
    }

    /// Compare and clear under the same lock, so a late reply from another
    /// pairing cannot clear the current one. The adapter may then remove
    /// that pairing's proof key once its token is no longer usable locally.
    public func clear(
        matching expected: PairedCredentials, tokenRemoved: () -> Void
    ) throws -> Bool {
        try serially {
            guard try readCredentials() == expected else { return false }
            try removeCredentials(tokenRemoved: tokenRemoved)
            return true
        }
    }

    private func readCredentials() throws -> PairedCredentials? {
        let values = try PairedKeychainItem.allCases.compactMap { item in
            try adapter.read(item: item).map { PairedKeychainValue(item: item, value: $0) }
        }
        return pairedCredentials(from: values)
    }

    private func removeCredentials(tokenRemoved: () -> Void) throws {
        try adapter.delete(item: .token)
        tokenRemoved()
        for item: PairedKeychainItem in [.deviceID, .baseURL] {
            try adapter.delete(item: item)
        }
    }

    private func serially<T>(_ operation: () throws -> T) throws -> T {
        lock.lock()
        do {
            let value = try operation()
            lock.unlock()
            return value
        } catch {
            let keychainError = error as? PairedKeychainError
            let shouldLog = keychainError != nil && !hasLogged
            if shouldLog { hasLogged = true }
            lock.unlock()
            if shouldLog, let keychainError { log(keychainError) }
            throw error
        }
    }
}
