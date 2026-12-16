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
/// complete protection would lose the write). One corrupt file drops
/// only itself; a file that merely cannot be read right now is kept.
/// The text never reaches a log.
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

    /// Every stored reply, oldest first. A file whose bytes are not a
    /// reply is logged and removed, so one bad file never hides the
    /// others. A file that cannot be read at all is only logged and
    /// kept (task 754): a locked phone, a file-protection refusal or a
    /// passing I/O error says nothing about the words inside, and
    /// deleting on it would lose the draft for good. It is left out of
    /// this load and read again on the next one.
    func load() -> [QueuedNotificationReply] {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        } catch {
            // No folder yet is the ordinary empty queue; anything else
            // (a locked or unreadable folder) keeps every file and is
            // named in the log instead of passing as empty.
            if FileManager.default.fileExists(atPath: directory.path) {
                storeLogger.error(
                    "unsent notification replies could not be listed: \(error.localizedDescription, privacy: .public)"
                )
            }
            return []
        }
        let decoder = JSONDecoder()
        let replies = files.compactMap { file -> QueuedNotificationReply? in
            guard file.pathExtension == "json",
                let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent)
            else { return nil }
            let data: Data
            do {
                data = try Data(contentsOf: file)
            } catch {
                storeLogger.error(
                    "an unsent notification reply could not be read and is kept: \(error.localizedDescription, privacy: .public)"
                )
                return nil
            }
            do {
                let reply = try decoder.decode(QueuedNotificationReply.self, from: data)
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

    /// Replies still to send: expired and failed left out (task 930).
    public func pending(now: Date = Date()) -> [QueuedNotificationReply] {
        store.load().filter { $0.failedAt == nil && !Self.isExpired($0, now: now) }
    }

    /// Failed replies (task 930): kept until retried or dismissed.
    public func failed() -> [QueuedNotificationReply] {
        store.load().filter { $0.failedAt != nil }
    }

    /// Marks one entry failed, keeping its words.
    @discardableResult
    public func markFailed(messageID: UUID, at now: Date = Date()) -> QueuedNotificationReply? {
        update(messageID) { $0.failedAt = now }
    }

    /// Puts a failed entry back among the waiting, stamped now.
    @discardableResult
    public func requeue(messageID: UUID, at now: Date = Date()) -> QueuedNotificationReply? {
        update(messageID) { $0.failedAt = nil; $0.queuedAt = now }
    }

    private func update(
        _ messageID: UUID, _ change: (inout QueuedNotificationReply) -> Void
    ) -> QueuedNotificationReply? {
        guard var entry = store.load().first(where: { $0.messageID == messageID }) else { return nil }
        change(&entry)
        do { try store.save(entry) } catch {
            storeLogger.error("a notification reply could not be updated: \(error.localizedDescription, privacy: .public)")
            return nil
        }
        return entry
    }

    /// Stores a reply and, past the cap, takes the oldest out. Returns the
    /// entries the cap pushed out, so the caller tells the owner.
    ///
    /// An entry in `protecting` is never pushed out (task 754): the
    /// sender names the replies it is dispatching, so a reply typed while
    /// a drain is awaiting maxd cannot evict the very entry being sent —
    /// which would tell the owner it was not sent and, on a retryable
    /// failure, lose it outright. When every entry over the cap is
    /// protected the queue stays over the cap until the next enqueue,
    /// which is the cheaper wrong.
    @discardableResult
    public func enqueue(
        _ reply: QueuedNotificationReply, protecting: Set<UUID> = []
    ) throws -> [QueuedNotificationReply] {
        try store.save(reply)
        // The cap bounds waiting entries; pushed-out ones turn failed.
        let waiting = store.load().filter { $0.failedAt == nil }
        var excess = waiting.count - Self.maxCount
        var dropped: [QueuedNotificationReply] = []
        for entry in waiting where excess > 0 {
            guard !protecting.contains(entry.messageID) else { continue }
            if markFailed(messageID: entry.messageID) != nil { dropped.append(entry) }
            excess -= 1
        }
        return dropped
    }

    /// Takes one entry out, once it is delivered or refused.
    public func remove(messageID: UUID) {
        store.remove(messageID: messageID)
    }

    /// Marks expired waiting entries failed (task 930) and returns
    /// them; a dispatching entry in `protecting` stays (task 754).
    public func expire(
        now: Date = Date(), protecting: Set<UUID> = []
    ) -> [QueuedNotificationReply] {
        store.load()
            .filter { $0.failedAt == nil && Self.isExpired($0, now: now) && !protecting.contains($0.messageID) }
            .filter { markFailed(messageID: $0.messageID, at: now) != nil }
    }
}
