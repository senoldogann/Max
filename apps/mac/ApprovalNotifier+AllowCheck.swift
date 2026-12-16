import Foundation
import MaxKit

/// The check a notification's Allow passes before it is sent (task 527),
/// and the failure report it shares with the send itself (task 501), split
/// out of `ApprovalNotifier` so neither file passes 400 lines.
extension ApprovalNotifier {
    /// The outcome that stops a notification's Allow, or nil when it may
    /// go out. A refusal sends nothing and opens Approvals. A failed read
    /// is reported like a failed send (`reportDecisionFailure`): an
    /// unreachable maxd or a 426 queues the allow again, with the failure
    /// notice that error earns; any other failure refuses. None of them
    /// counts as offering Allow.
    func allowBlockedOutcome(
        _ decision: QueuedApprovalDecision, with client: MaxClient, fromQueue: Bool
    ) async -> ApprovalDecisionSendOutcome? {
        let pending: [Approval]
        do {
            pending = try await client.listApprovals(
                status: .pending, limit: notificationAllowLookupLimit
            )
        } catch {
            guard notificationConnection.client(for: decision.localOrigin) === client else { return .retryLater }
            logger.warning(
                "approval allow not sent, lookup failed: \(error.localizedDescription, privacy: .public)"
            )
            return await reportDecisionFailure(error, decision: decision, fromQueue: fromQueue)
        }
        guard notificationConnection.client(for: decision.localOrigin) === client else { return .retryLater }
        switch notificationAllowDecision(approvalID: decision.approvalID, pending: pending) {
        case .send:
            return nil
        case .refuse(let unknownCategories):
            logger.warning(
                "approval allow refused, unknown categories: \(unknownCategories.joined(separator: ","), privacy: .public)"
            )
            removeFailureNotice(approvalID: decision.approvalID)
            openApprovals(approvalID: decision.approvalID)
            return .refused
        }
    }

    /// Tells the owner about one failed decision, as
    /// `approvalDecisionFailureOutcome` sorts it, and returns the queue
    /// outcome. A queued entry's notice was posted when it queued; a flush
    /// that still cannot reach maxd does not repost it on every poll.
    func reportDecisionFailure(
        _ error: Error, decision: QueuedApprovalDecision, fromQueue: Bool
    ) async -> ApprovalDecisionSendOutcome {
        let outcome = approvalDecisionSendOutcome(for: error)
        switch approvalDecisionFailureOutcome(for: error) {
        case .queueForReconnect:
            if !fromQueue {
                await postFailure(.couldNotSend, approvalID: decision.approvalID)
            }
        case .openApprovalsPanel:
            await postFailure(.couldNotSend, approvalID: decision.approvalID)
            openApprovals(approvalID: decision.approvalID)
        case .alreadyDecided:
            // A 409 is final and silent; a stale notice comes down.
            removeFailureNotice(approvalID: decision.approvalID)
        case .postNotice(let notice):
            if !(fromQueue && outcome == .retryLater) {
                await postFailure(notice, approvalID: decision.approvalID)
            }
        }
        return outcome
    }
}
