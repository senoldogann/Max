import CryptoKit
import Foundation
import os

private let storeLogger = Logger(subsystem: "dev.senoldogan.max", category: "NotificationReplies")

/// The pairing scope of one endpoint, as `MaxClient.pendingChatScope()`.
/// Also used where no client can be built yet, as on a Mac whose token
/// file is not readable, so the files a notification reply leaves are
/// found again under the same name (task 461).
nonisolated func pairingScope(baseURL: URL) -> String {
    let payload = Data("max-chat-outbox-v1\0\(baseURL.absoluteString)".utf8)
    return SHA256.hash(data: payload).map { String(format: "%02x", $0) }.joined()
}

/// The answers typed on notifications that are not delivered yet, one JSON
/// file per answer, kept the way `PendingChatStore` keeps unsent chat
/// messages: under `Application Support/Max/NotificationReplies/<pairing
/// scope>/`, the folder at 0700 and each file at 0600, excluded from
/// backups, and on iOS protected until the first unlock after a restart
/// (a notification action can run while the phone is locked again, so
/// complete protection would lose the write). One unreadable file drops
/// only itself. The text never reaches a log.
public struct NotificationReplyStore: Sendable {
    /// The folder under Application Support/Max that holds every pairing's
    /// folder.
    static let folderName = "NotificationReplies"

    let directory: URL

    init(directory: URL) {
        self.directory = directory
    }

    /// The store of the pairing with this endpoint, or nil when the system
    /// has no Application Support folder.
    public static func forPairing(baseURL: URL) -> NotificationReplyStore? {
        guard let root = rootDirectory() else { return nil }
        return NotificationReplyStore(
            directory: root.appendingPathComponent(pairingScope(baseURL: baseURL), isDirectory: true)
        )
    }

    /// The store of the pairing this client talks to.
    public static func forPairing(client: MaxClient) -> NotificationReplyStore? {
        forPairing(baseURL: client.baseURL)
    }

    /// Deletes every pairing's unsent replies, as when this device unpairs
    /// or pairs again: an answer must not go out through another pairing.
    /// A missing folder is not an error.
    public static func removeAll() {
        guard let root = rootDirectory(), FileManager.default.fileExists(atPath: root.path) else { return }
        do {
            try FileManager.default.removeItem(at: root)
        } catch {
            storeLogger.error(
                "unsent notification replies could not be removed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    private static func rootDirectory() -> URL? {
        guard let support = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first else { return nil }
        return support
            .appendingPathComponent("Max", isDirectory: true)
            .appendingPathComponent(folderName, isDirectory: true)
    }

    /// Every stored reply, oldest first. A file that cannot be read is
    /// logged and removed, so one bad file never hides the others.
    func load() -> [QueuedNotificationReply] {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        } catch {
            return []
        }
        let decoder = JSONDecoder()
        let replies = files.compactMap { file -> QueuedNotificationReply? in
            guard file.pathExtension == "json",
                let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent)
            else { return nil }
            do {
                let reply = try decoder.decode(QueuedNotificationReply.self, from: Data(contentsOf: file))
                guard reply.messageID == id else { throw CocoaError(.fileReadCorruptFile) }
                return reply
            } catch {
                storeLogger.error(
                    "an unsent notification reply was unreadable and is dropped: \(error.localizedDescription, privacy: .public)"
                )
                try? FileManager.default.removeItem(at: file)
                return nil
            }
        }
        return replies.sorted { ($0.queuedAt, $0.messageID.uuidString) < ($1.queuedAt, $1.messageID.uuidString) }
    }

    func save(_ reply: QueuedNotificationReply) throws {
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )
        let data = try JSONEncoder().encode(reply)
        var file = url(for: reply.messageID)
        #if os(iOS)
            try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #else
            try data.write(to: file, options: .atomic)
        #endif
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? file.setResourceValues(values)
    }

    func remove(messageID: UUID) {
        let file = url(for: messageID)
        guard FileManager.default.fileExists(atPath: file.path) else { return }
        do {
            try FileManager.default.removeItem(at: file)
        } catch {
            storeLogger.error(
                "a sent notification reply could not be removed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    func url(for messageID: UUID) -> URL {
        directory.appendingPathComponent(messageID.uuidString).appendingPathExtension("json")
    }
}

/// The rules over the stored replies (task 461): how long one may wait and
/// how many are kept. Every entry is a distinct answer, so nothing replaces
/// anything: entries leave when a send delivers or refuses them, when they
/// expire, or when the cap pushes the oldest out. A crash mid-send leaves
/// the entry, and the retry of a message that did land is the same message
/// id, so the engine keeps one message.
public struct NotificationReplyQueue: Sendable {
    /// How long an answer may wait before it is dropped with a notice:
    /// one day. A reply answers what a run just said; a day covers a Mac
    /// asleep overnight or a phone without Tailscale for the evening, and
    /// past it the chat has likely moved on, so an old "yes, send it" must
    /// not land unseen. Until then it shows in its chat as waiting.
    public static let lifetime: TimeInterval = 24 * 60 * 60
    /// The most entries kept; a newer reply pushes the oldest out.
    public static let maxCount = 20

    let store: NotificationReplyStore

    public init(store: NotificationReplyStore) {
        self.store = store
    }

    /// The queue of the pairing this client talks to, or nil when there is
    /// no Application Support folder.
    public static func forPairing(client: MaxClient) -> NotificationReplyQueue? {
        NotificationReplyStore.forPairing(client: client).map(NotificationReplyQueue.init(store:))
    }

    /// The queue of the pairing with this endpoint.
    public static func forPairing(baseURL: URL) -> NotificationReplyQueue? {
        NotificationReplyStore.forPairing(baseURL: baseURL).map(NotificationReplyQueue.init(store:))
    }

    /// Whether an entry is too old to send. An entry dated far in the
    /// future (a clock set back after it was written) counts as expired
    /// too, so it can never wait longer than its lifetime.
    public static func isExpired(_ reply: QueuedNotificationReply, now: Date) -> Bool {
        abs(now.timeIntervalSince(reply.queuedAt)) > lifetime
    }

    /// The queued replies, oldest first, expired ones left out.
    public func pending(now: Date = Date()) -> [QueuedNotificationReply] {
        store.load().filter { !Self.isExpired($0, now: now) }
    }

    /// Stores a reply and, past the cap, takes the oldest out. Returns the
    /// entries the cap pushed out, so the caller tells the owner.
    @discardableResult
    public func enqueue(_ reply: QueuedNotificationReply) throws -> [QueuedNotificationReply] {
        try store.save(reply)
        let stored = store.load()
        let dropped = Array(stored.prefix(max(0, stored.count - Self.maxCount)))
        for entry in dropped {
            store.remove(messageID: entry.messageID)
        }
        return dropped
    }

    /// Takes one entry out, once it is delivered or refused.
    public func remove(messageID: UUID) {
        store.remove(messageID: messageID)
    }

    /// Takes the expired entries out and returns them, so the caller
    /// tells the owner they were never sent.
    public func removeExpired(now: Date = Date()) -> [QueuedNotificationReply] {
        let expired = store.load().filter { Self.isExpired($0, now: now) }
        for entry in expired {
            store.remove(messageID: entry.messageID)
        }
        return expired
    }
}
