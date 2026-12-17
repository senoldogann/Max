import AppKit
import Foundation
import MaxKit
import UserNotifications

/// The presentation completion handler, carried to the main actor so
/// it is called there once the decision has read whether Max is
/// active. Unchecked: the handler is an Objective-C block the system
/// lets any thread call, and it is called exactly once, on the main
/// actor.
private nonisolated struct PresentationCompletion: @unchecked Sendable {
    let handler: (UNNotificationPresentationOptions) -> Void
}

/// The notification center delegate: how a banner shows and what its
/// click or action does. Split out of `ApprovalNotifier.swift` so that
/// file stays under 400 lines.
extension ApprovalNotifier: UNUserNotificationCenterDelegate {
    /// While Max is the active app, no notification banners or
    /// sounds, whatever its kind (task 884), the same rule the
    /// iPhone applies: an approval, secret or help card is already
    /// in the app. Everything presents nothing, because the app
    /// already shows what it is about. A notification with
    /// no kind of its own, such as a device asking to pair, is quiet
    /// here too: its panel is already on screen while Max is active,
    /// and it is only posted while Max is not.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        var payload: [String: Any] = [:]
        for (key, value) in notification.request.content.userInfo {
            if let key = key as? String {
                payload[key] = value
            }
        }
        let kind = pushKind(userInfo: payload)
        let completion = PresentationCompletion(handler: completionHandler)
        Task { @MainActor in
            switch pushPresentation(
                kind: kind, appInForeground: NSApp.isActive, openConversationID: nil
            ) {
            case .banner:
                completion.handler([.banner, .list, .sound])
            case .refreshOpenChat, .quiet:
                completion.handler([])
            }
        }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let actionID = response.actionIdentifier
        let request = response.notification.request
        let content = request.content
        if actionID == UNNotificationDefaultActionIdentifier {
            var payload: [String: Any] = [:]
            for (key, value) in content.userInfo {
                if let key = key as? String {
                    payload[key] = value
                }
            }
            if let line = PushReceipt.openedLogLine(userInfo: payload) {
                logger.info("\(line, privacy: .public)")
            }
        }
        let origin = content.userInfo[Self.localOriginKey] as? String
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
            let heldNotice = content.categoryIdentifier == notificationReplyNoticeCategoryID ? request.identifier : nil
            Task { @MainActor in
                if let heldNotice, self.recoverHeldReply(noticeID: heldNotice) { return }
                await self.respondToRun(
                    actionID: actionID, conversationID: conversationID, runID: runID,
                    replyText: replyText, origin: origin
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
                    await self.decide(id: approvalID, allow: true, summary: summary, origin: origin)
                } else {
                    self.openApprovals(approvalID: approvalID)
                }
            case Self.denyActionID:
                if let approvalID {
                    await self.decide(id: approvalID, allow: false, summary: summary, origin: origin)
                }
            default:
                self.openApprovals(approvalID: approvalID)
            }
        }
        completionHandler()
    }
}
