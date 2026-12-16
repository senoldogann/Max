import Foundation
import UserNotifications
import os

/// The local notice an answer typed on a notification earns when it does
/// not reach maxd at once (task 461), the reply's counterpart of
/// `ApprovalDecisionFailureNotice`. One notice per answer, keyed by its
/// message id: a later state replaces it, and delivery takes it down.
public struct NotificationReplyNotice: Equatable, Sendable {
    public enum Reason: Equatable, Sendable {
        /// Queued: maxd could not be reached. It goes out on the next
        /// usable connection and shows in its chat as waiting until then.
        case waiting
        /// Never sent: maxd refused it (the chat was deleted), it waited
        /// past `NotificationReplyQueue.lifetime`, the queue cap pushed it
        /// out, or there was no pairing to send it through. The body
        /// quotes the words, so the owner can write them again.
        case notSent
        /// The words are still stored but do not belong to this connection.
        case needsReview
    }

    public let reason: Reason
    public let reply: QueuedNotificationReply

    public init(reason: Reason, reply: QueuedNotificationReply) {
        self.reason = reason
        self.reply = reply
    }

    /// The longest excerpt of the answer the body quotes.
    static let excerptLength = 120

    /// The notice's title in one locale.
    public func title(locale: Locale) -> String {
        switch reason {
        case .waiting:
            String(localized: LocalizedStringResource("Your reply is waiting to send", table: "Push", locale: locale, bundle: .module))
        case .needsReview:
            String(localized: LocalizedStringResource("Review your reply", table: "Push", locale: locale, bundle: .module))
        case .notSent:
            String(localized: LocalizedStringResource("Your answer didn’t reach Max", table: "Push", locale: locale, bundle: .module))
        }
    }

    /// The notice's body in one locale.
    public func body(locale: Locale) -> String {
        switch reason {
        case .waiting:
            return String(
                localized: LocalizedStringResource(
                    "Max will send it when the connection is back.", table: "Push", locale: locale, bundle: .module
                )
            )
        case .needsReview:
            return String(
                localized: LocalizedStringResource(
                    "Max won’t retry this reply here. Tap to copy it.", table: "Push", locale: locale, bundle: .module
                )
            )
        case .notSent:
            let excerpt = markdownPreview(Self.excerpt(of: reply.text))
            return String(
                localized: LocalizedStringResource(
                    "Max couldn’t send “\(excerpt)”. Open the chat to write it again.", table: "Push",
                    locale: locale, bundle: .module
                )
            )
        }
    }

    /// The user info the notice carries: tapping it opens the chat the
    /// answer was for, through `pushKind(userInfo:)` like every other
    /// notification.
    public var userInfo: [String: String] {
        ["kind": "notification_reply_failed", "conversation_id": reply.conversationID]
    }

    /// The notice's request identifier, stable per answer.
    public var requestIdentifier: String {
        notificationReplyNoticeIdentifier(messageID: reply.messageID)
    }

    static func excerpt(of text: String) -> String {
        guard text.count > excerptLength else { return text }
        return String(text.prefix(excerptLength)) + "…"
    }
}

/// The request identifier of one answer's notice.
public func notificationReplyNoticeIdentifier(messageID: UUID) -> String {
    "notification-reply-\(messageID.uuidString)"
}

/// The category the notice is posted with. It has no actions; the Mac's
/// delegate reads it to open the chat on a click.
public let notificationReplyNoticeCategoryID = "RUN_REPLY_FAILED"

/// Posts and takes down the notices; the live one is the notification
/// center, a test records them.
@MainActor
public protocol NotificationReplyNoticePosting: AnyObject {
    func post(_ notice: NotificationReplyNotice) async
    func remove(messageID: UUID)
}

/// The notification center adapter, the same on the iPhone and the Mac.
/// A posting failure can only be logged: there is no other channel left
/// to tell the owner through.
@MainActor
public final class SystemNotificationReplyNotices: NotificationReplyNoticePosting {
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "NotificationReplies")

    public init() {}

    public func post(_ notice: NotificationReplyNotice) async {
        let content = UNMutableNotificationContent()
        content.title = notice.title(locale: .current)
        content.body = notice.body(locale: .current)
        content.sound = .default
        content.categoryIdentifier = notificationReplyNoticeCategoryID
        content.userInfo = notice.userInfo
        let request = UNNotificationRequest(
            identifier: notice.requestIdentifier, content: content, trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
        } catch {
            logger.error(
                "posting the reply notice for chat \(notice.reply.conversationID, privacy: .public) failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    public func remove(messageID: UUID) {
        let identifier = notificationReplyNoticeIdentifier(messageID: messageID)
        let center = UNUserNotificationCenter.current()
        center.removeDeliveredNotifications(withIdentifiers: [identifier])
        center.removePendingNotificationRequests(withIdentifiers: [identifier])
    }
}
