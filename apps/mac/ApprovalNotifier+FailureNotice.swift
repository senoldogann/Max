import AppKit
import Foundation
import MaxKit
import UserNotifications

/// The failure notice a refused notification decision posts (task 501),
/// split out of `ApprovalNotifier` so neither file passes 400 lines. The
/// category and the queue are main's (task 463); the 426 tap that re-runs
/// the connect and version check is this task's.
extension ApprovalNotifier {
    /// Posts one failed answer's local notice, the same notice the
    /// iPhone posts. A second failure for the same approval replaces
    /// the first notice, and the notice stays up until the approval is
    /// no longer pending. Tapping the 426 notice re-runs the connect
    /// and version check; tapping the other opens Approvals.
    func postFailure(
        _ notice: ApprovalDecisionFailureNotice, approvalID: String
    ) async {
        let content = UNMutableNotificationContent()
        content.title = notice.title(locale: .current)
        content.body = notice.body(locale: .current)
        content.sound = .default
        content.categoryIdentifier = Self.failedCategoryID
        // The notice's own user info carries its kind, the same shape
        // the iPhone posts, so the presentation rule reads it
        // (task 884); the tap keys are this app's addition.
        var userInfo: [AnyHashable: Any] = notice.userInfo(approvalID: approvalID)
        userInfo[Self.failureTapKey] =
            notice == .couldNotSend ? Self.failureTapApprovals : Self.failureTapUpdate
        content.userInfo = userInfo
        let request = UNNotificationRequest(
            identifier: notice.requestIdentifier(approvalID: approvalID),
            content: content,
            trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
            failedNoticeIDs.insert(approvalID)
            saveRememberedIDs()
        } catch {
            logger.error(
                "posting the failed-answer notice for approval \(approvalID, privacy: .public) failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    /// Takes one approval's failure notice down and forgets it.
    func removeFailureNotice(approvalID: String) {
        if failedNoticeIDs.remove(approvalID) != nil {
            saveRememberedIDs()
        }
        let identifier = approvalDecisionFailureNoticeIdentifier(approvalID: approvalID)
        let center = UNUserNotificationCenter.current()
        center.removeDeliveredNotifications(withIdentifiers: [identifier])
        center.removePendingNotificationRequests(withIdentifiers: [identifier])
    }

    /// True once per 426-notice tap that no root view has handled yet.
    func consumeReconnectRequest() -> Bool {
        defer { pendingReconnectRequest = false }
        return pendingReconnectRequest
    }

    /// A tap on the 426 failure notice: focus the main window and ask
    /// the root view to re-run its connect and version check. The check
    /// decides what shows; the update screen is never forced.
    func requestReconnect() {
        pendingReconnectRequest = true
        reconnectRequestCount += 1
        NSApp.activate()
        AppWindows.main?.makeKeyAndOrderFront(nil)
    }
}
