import CryptoKit
import Darwin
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

    /// Failed replies and claims live in subfolders (task 936): a
    /// pre-930 reader lists only this folder, ignores `failedAt`, and
    /// would auto-send/expire a failed entry among the waiting.
    var failedDirectory: URL { directory.appendingPathComponent("failed", isDirectory: true) }
    var claimsDirectory: URL { directory.appendingPathComponent("claims", isDirectory: true) }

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
    func load() -> [QueuedNotificationReply] { load(from: directory) }
    func loadFailed() -> [QueuedNotificationReply] { load(from: failedDirectory) }

    private func load(from folder: URL) -> [QueuedNotificationReply] {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        } catch {
            // No folder yet is the ordinary empty queue; anything else
            // (a locked or unreadable folder) keeps every file and is
            // named in the log instead of passing as empty.
            if FileManager.default.fileExists(atPath: folder.path) {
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

    /// Failed entries never land in the dispatch queue (task 936).
    func save(_ reply: QueuedNotificationReply) throws {
        let folder = reply.failedAt == nil ? directory : failedDirectory
        try FileManager.default.createDirectory(
            at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )
        let data = try JSONEncoder().encode(reply)
        var file = folder.appendingPathComponent(reply.messageID.uuidString).appendingPathExtension("json")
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
        // The claim file stays (task 959): unlinking it under a live
        // flock would let the next claimant lock a fresh inode beside
        // the holder. An empty claim file per message is the cost.
        for file in [url(for: messageID), failedURL(for: messageID)] { removeFile(file) }
    }

    func removeQueued(messageID: UUID) { removeFile(url(for: messageID)) }
    func removeFailed(messageID: UUID) { removeFile(failedURL(for: messageID)) }

    /// A missing file is the ordinary case; any other failure leaves a
    /// copy behind for `reconcile`, so it is named in the log.
    private func removeFile(_ file: URL) {
        do {
            try FileManager.default.removeItem(at: file)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            return
        } catch {
            storeLogger.error(
                "a notification reply file could not be removed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    func failedURL(for messageID: UUID) -> URL {
        failedDirectory.appendingPathComponent(messageID.uuidString).appendingPathExtension("json")
    }
    private func claimURL(for messageID: UUID) -> URL {
        claimsDirectory.appendingPathComponent(messageID.uuidString).appendingPathExtension("claim")
    }

    /// Hiding step of `markFailed` (task 955): one `rename(2)` takes
    /// the entry out of the old reader's folder, so no crash point
    /// leaves a waiting copy beside the failed one. The rewrite that
    /// stamps `failedAt` happens after, inside `failed/`.
    func moveToFailed(messageID: UUID) -> Bool {
        try? FileManager.default.createDirectory(
            at: failedDirectory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        if rename(url(for: messageID).path, failedURL(for: messageID).path) == 0 { return true }
        if errno != ENOENT {
            storeLogger.error("a notification reply could not be moved to failed: errno \(errno, privacy: .public)")
        }
        return false
    }

    /// Single claim every dispatch takes first (task 936), held as a
    /// `flock` on the claim file for the whole dispatch (task 959):
    /// ownership is the open fd, so there is no check-then-unlink
    /// window between processes, and the kernel frees the claim when
    /// a holder dies. A non-empty file is an old build's token claim
    /// (task 955), which holds no lock: it is honoured for ten
    /// minutes, then taken over as crashed.
    func claim(messageID: UUID, now: Date = Date()) -> NotificationReplyClaim? {
        try? FileManager.default.createDirectory(
            at: claimsDirectory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let fd = open(claimURL(for: messageID).path, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { return nil }
        guard flock(fd, LOCK_EX | LOCK_NB) == 0 else { close(fd); return nil }
        var info = stat()
        if fstat(fd, &info) == 0, info.st_size > 0 {
            let modified = Date(timeIntervalSince1970: TimeInterval(info.st_mtimespec.tv_sec))
            guard now.timeIntervalSince(modified) > 600 else {
                flock(fd, LOCK_UN); close(fd); return nil
            }
            ftruncate(fd, 0)
        }
        return NotificationReplyClaim(fd: fd)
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

    /// Replies still to send: expired left out, failed kept apart.
    public func pending(now: Date = Date()) -> [QueuedNotificationReply] {
        reconcile()
        return store.load().filter { $0.failedAt == nil && !Self.isExpired($0, now: now) }
    }

    /// Failed replies: kept until retried or dismissed (task 936).
    public func failed() -> [QueuedNotificationReply] {
        reconcile()
        return store.loadFailed()
    }

    /// Reconcile (task 936): both copies on disk, newer stamp wins;
    /// also moves 930 leftovers out of the queue folder. An entry in
    /// `failed/` is failed even without `failedAt` (task 955: the
    /// rename landed, the stamp did not), stamped no later than its
    /// queueing for the comparison, so a later requeue still wins.
    private func reconcile() {
        let failed = store.loadFailed()
        for entry in store.load() {
            guard let copy = failed.first(where: { $0.messageID == entry.messageID }) else {
                if entry.failedAt != nil, (try? store.save(entry)) != nil {
                    store.removeQueued(messageID: entry.messageID)
                }
                continue
            }
            if entry.failedAt == nil, entry.queuedAt > (copy.failedAt ?? copy.queuedAt) {
                store.removeFailed(messageID: entry.messageID)
            } else { store.removeQueued(messageID: entry.messageID) }
        }
    }

    /// Marks failed (task 955): rename into `failed/` first, the
    /// single step that hides it from an old reader, then rewrite
    /// it there with `failedAt`. A crash between the steps leaves a
    /// failed entry without the stamp, which reconcile still keeps
    /// failed; the next mark stamps it.
    @discardableResult
    public func markFailed(messageID: UUID, at now: Date = Date()) -> QueuedNotificationReply? {
        if var entry = store.loadFailed().first(where: { $0.messageID == messageID }) {
            if entry.failedAt == nil { entry.failedAt = now; try? store.save(entry) }
            return entry
        }
        guard var entry = store.load().first(where: { $0.messageID == messageID }),
            store.moveToFailed(messageID: messageID)
        else { return nil }
        entry.failedAt = now
        do { try store.save(entry) } catch {
            // Already hidden in `failed/`; only the stamp is missing.
            storeLogger.error("a notification reply could not be stamped failed: \(error.localizedDescription, privacy: .public)")
        }
        return entry
    }

    /// Back among the waiting, stamped now (task 955): the waiting
    /// copy is written first, the failed one removed after; a
    /// duplicate there only resends what the owner asked to retry.
    @discardableResult
    public func requeue(messageID: UUID, at now: Date = Date()) -> QueuedNotificationReply? {
        guard var entry = store.loadFailed().first(where: { $0.messageID == messageID }) else { return nil }
        entry.failedAt = nil; entry.queuedAt = now
        do { try store.save(entry) } catch {
            storeLogger.error("a notification reply could not be requeued: \(error.localizedDescription, privacy: .public)")
            return nil
        }
        store.removeFailed(messageID: messageID)
        return entry
    }

    public func claim(messageID: UUID) -> NotificationReplyClaim? {
        store.claim(messageID: messageID)
    }

    /// Claim plus re-read (task 955): the snapshot a drain loaded
    /// before claiming may be stale bytes by the time the claim
    /// lands — the first sender sent and removed the entry, or it
    /// changed. Gone or changed releases the claim and skips.
    public func claimWaiting(_ reply: QueuedNotificationReply) -> NotificationReplyClaim? {
        guard let claim = store.claim(messageID: reply.messageID) else { return nil }
        guard store.load().first(where: { $0.messageID == reply.messageID }) == reply else {
            claim.release()
            return nil
        }
        return claim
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
        reconcile()
        try store.save(reply)
        // The cap bounds waiting entries; pushed-out ones turn failed.
        // An entry another process holds is skipped, not moved (task
        // 963): its send may still end retryLater, and a failed entry
        // is never retried by the drain. The next enqueue re-checks it.
        let waiting = store.load().filter { $0.failedAt == nil }
        var excess = waiting.count - Self.maxCount
        var dropped: [QueuedNotificationReply] = []
        for entry in waiting where excess > 0 {
            guard !protecting.contains(entry.messageID),
                let claim = store.claim(messageID: entry.messageID)
            else { continue }
            if markFailed(messageID: entry.messageID) != nil { dropped.append(entry) }
            claim.release()
            excess -= 1
        }
        return dropped
    }

    /// Takes one entry out, once it is delivered or refused.
    public func remove(messageID: UUID) {
        store.remove(messageID: messageID)
    }

    /// Marks expired waiting entries failed (task 930) and returns
    /// them; a dispatching entry in `protecting` stays (task 754), and
    /// so does one another process holds (task 963): the claim is the
    /// same flock the drain takes, held across the move so no dispatch
    /// can start between the check and the rename. A skipped entry is
    /// re-checked on the next pass.
    public func expire(
        now: Date = Date(), protecting: Set<UUID> = []
    ) -> [QueuedNotificationReply] {
        reconcile()
        return store.load()
            .filter { $0.failedAt == nil && Self.isExpired($0, now: now) && !protecting.contains($0.messageID) }
            .filter { entry in
                guard let claim = store.claim(messageID: entry.messageID) else { return false }
                defer { claim.release() }
                return markFailed(messageID: entry.messageID, at: now) != nil
            }
    }
}

/// One held dispatch claim (task 959): the flock lives on this fd
/// until `release()`, or until the holder goes away and the kernel
/// closes it. Only the holder can release; there is no token another
/// process could present, and releasing twice frees nothing extra.
public final class NotificationReplyClaim: @unchecked Sendable {
    private var fd: Int32
    private let lock = NSLock()

    init(fd: Int32) { self.fd = fd }

    public func release() {
        lock.lock()
        defer { lock.unlock() }
        guard fd >= 0 else { return }
        flock(fd, LOCK_UN)
        close(fd)
        fd = -1
    }

    deinit { if fd >= 0 { close(fd) } }
}
