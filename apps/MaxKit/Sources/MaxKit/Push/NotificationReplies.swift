import Foundation
import os

private let replyLogger = Logger(subsystem: "dev.senoldogan.max", category: "NotificationReplies")

/// The action id of the text input on a finished-run notification (task 461).
/// iOS and the Mac register it on their own finished-run category, and both
/// answer through the same queue below.
public let notificationReplyActionID = "RUN_REPLY"

/// Whether a notification of this kind offers the reply action: only a
/// finished run names the chat an answer belongs to. An approval, a secret
/// card and a blocked run have nothing to answer, and a payload that does
/// not decode has no chat.
public func canReplyFromNotification(kind: PushKind?) -> Bool {
    guard case .runFinished = kind else { return false }
    return true
}

/// One answer typed on a finished-run notification and not delivered yet.
///
/// `messageID` is the id the engine's idempotent message PUT is keyed on:
/// a retry of the same entry replays the same message and never makes a
/// second one, so a reply that was posted but whose answer was lost is
/// safe to send again.
public struct QueuedNotificationReply: Codable, Equatable, Sendable {
    public let conversationID: String
    public let text: String
    public let messageID: UUID
    /// When the owner typed it, for expiry.
    public let queuedAt: Date

    public init(
        conversationID: String, text: String, messageID: UUID = UUID(), queuedAt: Date = Date()
    ) {
        self.conversationID = conversationID
        self.text = text
        self.messageID = messageID
        self.queuedAt = queuedAt
    }

    private enum CodingKeys: String, CodingKey {
        case conversationID, text, messageID, queuedAt
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        conversationID = try container.decode(String.self, forKey: .conversationID)
        text = try container.decode(String.self, forKey: .text)
        messageID = try container.decode(UUID.self, forKey: .messageID)
        // An entry stored before expiry existed is older than any answer
        // worth sending, so it reads as long expired and drops.
        queuedAt = try container.decodeIfPresent(Date.self, forKey: .queuedAt) ?? .distantPast
    }
}

/// What one attempt to post a queued reply means for the queue.
public enum NotificationReplySendOutcome: Equatable, Sendable {
    /// maxd took the message: the entry leaves the queue.
    case delivered
    /// maxd answered and refused it (a chat that no longer exists, a chat
    /// with a reply in flight, an answer this build may not send): the
    /// entry leaves the queue, because sending it again cannot change it.
    case refused
    /// The reply could not reach maxd, or this build must update first
    /// (426): the entry stays for the next usable connection.
    case retryLater
}

/// The queue outcome one send failure means, as a pure function of the
/// error. A reply is idempotent on its message id, so a failure that does
/// not say maxd refused it keeps the entry: sending it again cannot make a
/// second message, and losing the owner's words is worse. That is why an
/// unknown error (no client could be built, a Keychain that would not
/// open) and a 5xx (maxd restarting, 503 while it stops) keep it, unlike
/// an approval answer, which must not be retried against a decided
/// approval.
public func notificationReplySendOutcome(for error: Error) -> NotificationReplySendOutcome {
    guard let clientError = error as? MaxClientError else { return .retryLater }
    if isConnectionError(clientError) { return .retryLater }
    switch clientError {
    case .updateNeeded:
        return .retryLater
    case .http(let statusCode, _):
        return statusCode >= 500 || statusCode == 426 ? .retryLater : .refused
    case .tailnetUnreachable:
        return .retryLater
    case .policy, .invalidResponse, .invalidURL, .decodingFailed, .streamEndedEarly, .deviceTokenRejected:
        return .refused
    }
}

/// Posts one reply through the idempotent message PUT: the entry's own id
/// is the message id, so a retry never makes a second message.
public func sendNotificationReply(
    _ reply: QueuedNotificationReply, with client: MaxClient
) async throws {
    _ = try await client.sendQueuedMessage(
        conversationID: reply.conversationID, text: reply.text, messageID: reply.messageID
    )
}

/// The replies typed on notifications that could not be sent yet, kept as
/// JSON in `UserDefaults` so they survive the process, on the iPhone and
/// the Mac alike (task 461). Every entry is a distinct answer, so nothing
/// replaces anything: entries leave when a send delivers or refuses them,
/// when they expire, or when the cap pushes the oldest out. A crash
/// mid-send leaves the entry, and the retry of a message that did land is
/// the same message id, so the engine keeps one message.
public struct NotificationReplyQueue {
    /// The `UserDefaults` key holding the queue JSON.
    public static let defaultsKey = "queuedNotificationReplies"
    /// How long an entry may wait. A reply is not tied to a short-lived
    /// approval, so it keeps for a week; after that the owner has long
    /// seen the chat.
    public static let maxAge: TimeInterval = 7 * 24 * 60 * 60
    /// The most entries kept; a newer reply pushes the oldest out.
    public static let maxCount = 20

    private let defaults: UserDefaults

    public init(defaults: UserDefaults) {
        self.defaults = defaults
    }

    /// The queued replies, oldest first, expired ones left out.
    /// Unreadable stored data is logged and cleared rather than trapping
    /// every later launch or silently swallowing the answers it held.
    public func pending(now: Date = Date()) -> [QueuedNotificationReply] {
        stored().filter { !Self.isExpired($0, now: now) }
    }

    /// Whether an entry is too old to send.
    public static func isExpired(_ reply: QueuedNotificationReply, now: Date) -> Bool {
        now.timeIntervalSince(reply.queuedAt) > maxAge
    }

    /// Queues a reply and, past the cap, pushes the oldest out. Expired
    /// entries stay stored until `flush` drops them.
    public func enqueue(_ reply: QueuedNotificationReply) {
        var queued = stored()
        queued.append(reply)
        while queued.count > Self.maxCount {
            let dropped = queued.removeFirst()
            replyLogger.warning(
                "reply queue at cap \(Self.maxCount, privacy: .public), dropped the oldest for chat \(dropped.conversationID, privacy: .public)"
            )
        }
        save(queued)
    }

    /// Takes one entry out, once it is delivered or refused.
    public func remove(messageID: UUID) {
        save(stored().filter { $0.messageID != messageID })
    }

    /// Empties the queue, as when this device unpairs: its answers must
    /// not go out through a later pairing.
    public func clear() {
        defaults.removeObject(forKey: Self.defaultsKey)
    }

    /// Sends the queued replies oldest first through `send`, taking each
    /// delivered or refused entry out as it goes. An entry that still
    /// cannot reach maxd stays queued and the pass moves on to the next,
    /// so one stuck answer never blocks the others. Expired entries drop
    /// unsent. The caller guards against two flushes running at once. It
    /// runs on the caller's actor (`nonisolated(nonsending)`), so `send`
    /// and the queue never cross an isolation boundary.
    nonisolated(nonsending) public func flush(
        now: Date = Date(),
        send: (QueuedNotificationReply) async -> NotificationReplySendOutcome
    ) async {
        let all = stored()
        let expired = all.filter { Self.isExpired($0, now: now) }
        if !expired.isEmpty {
            replyLogger.warning(
                "dropping \(expired.count, privacy: .public) expired queued replies"
            )
            save(all.filter { !Self.isExpired($0, now: now) })
        }
        for reply in pending(now: now) {
            switch await send(reply) {
            case .delivered, .refused:
                remove(messageID: reply.messageID)
            case .retryLater:
                continue
            }
        }
    }

    private func stored() -> [QueuedNotificationReply] {
        guard let data = defaults.data(forKey: Self.defaultsKey) else { return [] }
        do {
            return try JSONDecoder().decode([QueuedNotificationReply].self, from: data)
        } catch {
            replyLogger.error(
                "queued notification replies unreadable, clearing them: \(error.localizedDescription, privacy: .public)"
            )
            defaults.removeObject(forKey: Self.defaultsKey)
            return []
        }
    }

    private func save(_ queued: [QueuedNotificationReply]) {
        do {
            defaults.set(try JSONEncoder().encode(queued), forKey: Self.defaultsKey)
        } catch {
            replyLogger.error(
                "queued notification replies could not be saved: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}
