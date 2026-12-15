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
    }

    /// A click on a finished run's banner or on a reply notice: the reply
    /// action sends the typed answer to the run's chat; any other click
    /// opens that chat, at the run when the banner names one.
    func respondToRun(actionID: String, conversationID: String?, runID: String?, replyText: String?) async {
        guard let conversationID, !conversationID.isEmpty else {
            NSApp.activate()
            return
        }
        if actionID == notificationReplyActionID {
            await reply(conversationID: conversationID, text: replyText ?? "")
        } else {
            openRun(conversationID: conversationID, runID: runID)
        }
    }

    /// Sends an answer typed on a finished run's banner, or queues it for
    /// the next poll that connects when maxd's token cannot be read yet.
    private func reply(conversationID: String, text: String) async {
        guard let client = connectedClient() else {
            await replies.reply(conversationID: conversationID, text: text, queue: replyQueue, send: nil)
            return
        }
        await replies.reply(conversationID: conversationID, text: text, queue: replyQueue) { reply in
            try await sendNotificationReply(reply, with: client)
        }
    }

    /// Sends the queued replies, oldest first, on a poll that connected.
    func drainQueuedReplies() async {
        guard let queue = replyQueue, let client = connectedClient() else { return }
        await replies.drain(queue: queue) { reply in
            try await sendNotificationReply(reply, with: client)
        }
    }
}
