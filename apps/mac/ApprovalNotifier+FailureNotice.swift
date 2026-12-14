import Foundation
import MaxKit
import UserNotifications

/// The failure notice a refused notification decision posts (task 501),
/// split out of `ApprovalNotifier` so neither file passes 400 lines.
extension ApprovalNotifier {
    /// Tells the owner the answer was refused. A second failure for the
    /// same approval replaces the first notice, and the notice stays up
    /// until the approval is no longer pending.
    func postFailureNotice(
        _ decision: (id: String, allow: Bool), notice: ApprovalDecisionFailureNotice
    ) async {
        let content = UNMutableNotificationContent()
        content.title = notice.title(allow: decision.allow)
        content.body = notice.body
        content.sound = .default
        content.categoryIdentifier = Self.failureCategoryID
        content.userInfo = [
            Self.approvalIDKey: decision.id,
            Self.failureTapKey: notice == .openApprovals
                ? Self.failureTapApprovals : Self.failureTapUpdate,
        ]
        let request = UNNotificationRequest(
            identifier: "approval-decision-failed-\(decision.id)",
            content: content, trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
            failedNoticeIDs.insert(decision.id)
            saveRememberedIDs()
        } catch {
            logger.warning(
                "approval failure notice failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}
