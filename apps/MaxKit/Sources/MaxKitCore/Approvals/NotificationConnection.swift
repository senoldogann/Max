import Foundation

/// A Mac's notification work follows a verified local device row, not just
/// a loopback address. Only the hash of these bytes leaves the connection.
public func notificationOriginBytes(
    endpoint: String, environment: String, deviceID: Int, createdAt: String
) -> Data {
    Data("max-local-notifications-v1\0\(endpoint)\0\(environment)\0\(deviceID)\0\(createdAt)".utf8)
}

/// The status poll owns the notifier's writable connection. A later poll
/// supersedes earlier results; starting a poll leaves the last verified
/// client in place until the newer poll completes.
public struct NotificationConnection<Client: AnyObject> {
    private var poll: UUID?
    private var client: Client?
    public private(set) var origin: String?

    public init() {}

    public mutating func beginPoll() -> UUID {
        let ticket = UUID()
        poll = ticket
        return ticket
    }

    /// A failed or unverified poll clears the writable client.
    public mutating func finishPoll(
        _ ticket: UUID, client: Client? = nil, origin: String? = nil
    ) -> Bool {
        guard poll == ticket else { return false }
        poll = nil
        self.client = origin == nil ? nil : client
        self.origin = client == nil ? nil : origin
        return true
    }

    /// A missing origin is not authority to use whichever client is up.
    public func client(for origin: String?) -> Client? {
        guard let origin, origin == self.origin else { return nil }
        return client
    }
}
