import AppKit
import Foundation
import MaxKit
import UserNotifications

/// The notifier's answers to a finished run's banner: the reply typed on it
/// (task 461) and the click that opens its chat; the delegate that routes
/// the click is in `ApprovalNotifier+Delegate.swift`. The reply's
/// steps are MaxKit's `NotificationReplySender`, the same as the iPhone's;
/// this only supplies the Mac's pairing and its client.
extension ApprovalNotifier {
    /// A finished run's banner, with the reply text input. The reply
    /// needs an unlocked Mac (`notificationReplyAction()`), as on iOS.
    static func runCategory() -> UNNotificationCategory {
        UNNotificationCategory(
            identifier: RunNotifier.categoryID, actions: [notificationReplyAction()],
            intentIdentifiers: [], options: []
        )
    }

    /// The banners this extension answers: a finished run, and the notice
    /// of a reply typed on one that is waiting or was not sent.
    nonisolated static func isRunResponse(category: String) -> Bool {
        category == RunNotifier.categoryID || category == notificationReplyNoticeCategoryID
    }

    /// The queue of this Mac's pairing with maxd, keyed by maxd's address
    /// and not its token, so a reply typed before the token can be read
    /// waits under the name the chat reads it from.
    private var replyQueue: NotificationReplyQueue? {
        NotificationReplyQueue.forPairing(baseURL: MacConnection.engineURL)
    }

    /// Tells this chat, the one the root shows now, whenever the queued
    /// replies change, so it shows those still waiting as pending.
    func showReplies(in session: ChatSession?) {
        replies.onChange = { [weak session] delivered in
            session?.showNotificationReplies(delivered: delivered)
        }
        // Manual retry keeps its origin (task 936): verified-origin
        // check plus this bound client, never another device row.
        session?.notificationReplyOrigin = { [weak self] in self?.notificationConnection.origin }
        session?.notificationReplySend = { [weak self] reply in
            guard let self else { throw URLError(.notConnectedToInternet) }
            try await sendBoundReply(reply)
        }
    }

    /// A click on a finished run's banner or on a reply notice: the reply
    /// action sends the typed answer to the run's chat; any other click
    /// opens that chat, at the run when the banner names one.
    func respondToRun(
        actionID: String, conversationID: String?, runID: String?, replyText: String?, origin: String?
    ) async {
        guard let conversationID, !conversationID.isEmpty else {
            NSApp.activate()
            return
        }
        if actionID == notificationReplyActionID {
            await reply(conversationID: conversationID, text: replyText ?? "", origin: origin)
        } else {
            openRun(conversationID: conversationID, runID: runID)
        }
    }

    /// Sends an answer typed on a finished run's banner, or queues it for
    /// the next poll that connects when maxd's token cannot be read yet.
    private func reply(conversationID: String, text: String, origin: String?) async {
        let bound = notificationConnection.client(for: origin) != nil
        let held = origin == nil || (!bound && notificationConnection.origin != nil)
        await replies.reply(
            conversationID: conversationID, text: text, queue: replyQueue,
            localOrigin: origin, waitingNotice: held ? .needsReview : .waiting,
            send: bound ? sendBoundReply : nil
        )
    }

    func drainQueuedReplies(origin: String) async {
        guard let queue = replyQueue, notificationConnection.client(for: origin) != nil else { return }
        await replies.drain(queue: queue, localOrigin: origin, send: sendBoundReply)
    }

    private func sendBoundReply(_ reply: QueuedNotificationReply) async throws {
        guard let client = notificationConnection.client(for: reply.localOrigin) else {
            throw URLError(.notConnectedToInternet)
        }
        try await sendNotificationReply(reply, with: client)
    }

    /// A notice for work with no matching connection offers an explicit
    /// copy of the full text, never an automatic send in another chat.
    func recoverHeldReply(noticeID: String) -> Bool {
        guard let reply = replyQueue?.pending().first(where: {
            notificationReplyNoticeIdentifier(messageID: $0.messageID) == noticeID
        }), notificationConnection.client(for: reply.localOrigin) == nil else { return false }
        let notice = NotificationReplyNotice(reason: .needsReview, reply: reply)
        let alert = NSAlert()
        alert.messageText = notice.title(locale: .current)
        alert.addButton(withTitle: String(localized: "Copy reply"))
        alert.addButton(withTitle: String(localized: "Cancel"))
        NSApp.activate()
        if alert.runModal() == .alertFirstButtonReturn {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(reply.text, forType: .string)
        }
        return true
    }
}
