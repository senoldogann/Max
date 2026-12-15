import AppKit
import Foundation
import MaxKit
import UserNotifications

/// The notification center delegate: how a banner shows and what its
/// click or action does. Split out of `ApprovalNotifier.swift` so that
/// file stays under 400 lines.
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
        if content.categoryIdentifier == Self.failedCategoryID {
            // A refused decision's notice: the 426 one re-runs the
            // connect and version check, the other opens Approvals.
            let tap = content.userInfo[Self.failureTapKey] as? String
            let approvalID = content.userInfo[Self.approvalIDKey] as? String
            Task { @MainActor in
                if tap == Self.failureTapUpdate {
                    self.requestReconnect()
                } else {
                    self.openApprovals(approvalID: approvalID)
                }
            }
            completionHandler()
            return
        }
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
        guard content.categoryIdentifier == Self.categoryID
            || content.categoryIdentifier == Self.denyOnlyCategoryID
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
