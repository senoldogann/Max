import AppKit
import Foundation
import MaxKit
import UserNotifications

/// The notifier's answers to its banners: the delegate that routes a click,
/// and the reply typed on a finished run's banner (task 461). The reply's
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

extension ApprovalNotifier: UNUserNotificationCenterDelegate {
    /// The app is running but its main window is not key (that is why the
    /// notification was posted), so the banner still shows.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let actionID = response.actionIdentifier
        let content = response.notification.request.content
        if Self.isRunResponse(category: content.categoryIdentifier) {
            // A scheduled run finished, or a reply typed on one did not
            // land: the reply action answers it in its chat (task 461), and
            // any other click opens that chat, at the run when it names one.
            let conversationID = content.userInfo[RunNotifier.conversationIDKey] as? String
            let runID = content.userInfo[RunNotifier.runIDKey] as? String
            let replyText = (response as? UNTextInputNotificationResponse)?.userText
            Task { @MainActor in
                await self.respondToRun(
                    actionID: actionID, conversationID: conversationID, runID: runID, replyText: replyText
                )
            }
            completionHandler()
            return
        }
        if content.categoryIdentifier == Self.failedCategoryID {
            let approvalID = content.userInfo[Self.approvalIDKey] as? String
            Task { @MainActor in self.openApprovals(approvalID: approvalID) }
            completionHandler()
            return
        }
        guard content.categoryIdentifier == Self.categoryID
            || content.categoryIdentifier == Self.openCategoryID
        else {
            // Another notifier's banner, such as a device asking to pair:
            // bring Max forward, where the app shows its own news.
            Task { @MainActor in NSApp.activate() }
            completionHandler()
            return
        }
        let approvalID = content.userInfo[Self.approvalIDKey] as? String
        let titleKeyRawValue = content.userInfo[Self.titleKeyKey] as? String
        let summary = content.userInfo["summary"] as? String
        Task { @MainActor in
            switch actionID {
            case Self.allowActionID:
                // The same rule that chose the category, checked again
                // here, as iOS does (task 319 round 3): a notification
                // an older app posted carries no title kind, and a
                // stored-text approval is opened and read on its card,
                // never allowed from the summary.
                if let approvalID,
                    approvalNotificationAllowPermitted(titleKeyRawValue: titleKeyRawValue)
                {
                    await self.decide(id: approvalID, allow: true, summary: summary)
                } else {
                    self.openApprovals(approvalID: approvalID)
                }
            case Self.denyActionID:
                if let approvalID {
                    await self.decide(id: approvalID, allow: false, summary: summary)
                }
            default:
                self.openApprovals(approvalID: approvalID)
            }
        }
        completionHandler()
    }
}
