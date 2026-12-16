import Foundation
import UserNotifications

/// The action id of the text input on a finished-run notification (task 461).
/// iOS and the Mac register it on their own finished-run category, and both
/// answer through `NotificationReplySender`.
public let notificationReplyActionID = "RUN_REPLY"

/// The localization keys of the reply action and the MaxKit tables they
/// live in: the action is built here with `bundle: .module`, so both apps
/// read these keys from MaxKit's catalogs. Listed so a test fails when one
/// goes missing from its table.
let notificationReplyActionKeys: [(key: String, table: String)] = [
    ("Reply", "Push"), ("Send", "Shared"), ("Answer Max", "Push"),
]

/// The text input on a finished-run notification (task 461), the same on
/// the iPhone and the Mac. A reply is a full owner message to an agent
/// that can act on the Mac, and new chats are Full Auto, so the action
/// needs an unlocked device (`.authenticationRequired`), as Allow and Deny
/// do: the owner still answers from the lock screen, after Face ID or
/// Touch ID. No `.foreground`: the answer is sent in the background.
public func notificationReplyAction() -> UNTextInputNotificationAction {
    UNTextInputNotificationAction(
        identifier: notificationReplyActionID,
        title: String(localized: "Reply", table: "Push", bundle: .module),
        options: notificationReplyActionOptions,
        textInputButtonTitle: String(localized: "Send", table: "Shared", bundle: .module),
        textInputPlaceholder: String(localized: "Answer Max", table: "Push", bundle: .module)
    )
}

/// The reply action's options, apart so a test pins them.
var notificationReplyActionOptions: UNNotificationActionOptions { [.authenticationRequired] }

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
    /// When the owner typed it, for expiry. A manual retry of a failed
    /// reply stamps it again, so the fresh attempt gets a full lifetime.
    public internal(set) var queuedAt: Date
    public let localOrigin: String?
    /// When sending ended for good (refused, expired, cap), task 930:
    /// the entry stays on disk, out of `pending`, until the owner
    /// retries or dismisses it, so the words never vanish behind a
    /// quiet foreground banner. Optional: older files decode as
    /// waiting, an older build ignores the field.
    public internal(set) var failedAt: Date?

    public init(
        conversationID: String, text: String, messageID: UUID = UUID(), queuedAt: Date = Date(),
        localOrigin: String? = nil, failedAt: Date? = nil
    ) {
        self.conversationID = conversationID
        self.text = text
        self.messageID = messageID
        self.queuedAt = queuedAt
        self.localOrigin = localOrigin
        self.failedAt = failedAt
    }
}

/// What one attempt to post a queued reply means for the queue.
public enum NotificationReplySendOutcome: Equatable, Sendable {
    /// maxd took the message: the entry leaves the queue.
    case delivered
    /// maxd answered and refused it (a chat that no longer exists, a
    /// message id already used for other text, a text it will not take):
    /// the entry leaves the queue, because sending it again cannot change
    /// it, and the owner gets a notice.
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
/// approval. A 426 arrives as `.updateNeeded`, never as `.http(426)`.
///
/// An answer that does not decode (`.decodingFailed`) or does not prove
/// itself (`.invalidResponse`) also keeps it (task 754): the PUT is
/// checked before its body is decoded, so either can arrive after maxd
/// accepted the message, and dropping the entry would drop the id with
/// it — the owner writing the words again would make a second message.
/// Replaying the same id is safe whether or not the first PUT landed.
public func notificationReplySendOutcome(for error: Error) -> NotificationReplySendOutcome {
    guard let clientError = error as? MaxClientError else { return .retryLater }
    if isConnectionError(clientError) { return .retryLater }
    switch clientError {
    case .updateNeeded:
        return .retryLater
    case .http(let statusCode, _):
        return statusCode >= 500 ? .retryLater : .refused
    case .tailnetUnreachable, .invalidResponse, .decodingFailed:
        return .retryLater
    case .policy, .invalidURL, .streamEndedEarly, .deviceTokenRejected:
        return .refused
    }
}

/// Posts one reply through the idempotent message PUT: the entry's own id
/// is the message id, so a retry never makes a second message. The reply
/// is typed, so its source is `composer`, sent only when the version
/// answer reports `message_source` (task 698). The version is read
/// first and a failed read throws, keeping the entry for a retry: a
/// retry that omitted a source the first attempt sent would conflict
/// with the stored message instead of answering with its run.
public func sendNotificationReply(
    _ reply: QueuedNotificationReply, with client: MaxClient
) async throws {
    let engine = try await client.serverInfo()
    _ = try await client.sendQueuedMessage(
        conversationID: reply.conversationID, text: reply.text, messageID: reply.messageID,
        source: engine.messageSource == true ? .composer : nil
    )
}
