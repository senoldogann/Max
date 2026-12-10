import Foundation

/// Approval decisions and the approval mode on `ChatSession`.
extension ChatSession {

    /// Sends the owner's decision for one pending approval. The card shows
    /// the final state on success, and maxd's own message when the approval
    /// is no longer pending.
    public func decideApproval(id: String, allow: Bool) async {
        guard let approval = transcript.approvals.first(where: { $0.id == id }),
            approval.status == .pending, !approval.isDeciding
        else { return }
        transcript = decidingApproval(id: id, in: transcript)
        do {
            let decided = try await client.decideApproval(id: id, allow: allow)
            transcript = decidedApproval(decided, in: transcript)
        } catch {
            transcript = failingApprovalDecision(
                id: id, message: decisionErrorMessage(for: error), in: transcript
            )
        }
    }

    /// Sets how risky actions run in the open conversation. The mode updates
    /// from the conversation maxd answers with; a failure keeps the old mode
    /// and shows as `approvalModeError` by the switch.
    public func setApprovalMode(_ mode: ApprovalMode) async {
        guard let conversationID, approvalMode != mode else { return }
        do {
            let updated = try await client.setApprovalMode(
                conversationID: conversationID, mode: mode
            )
            guard self.conversationID == conversationID else { return }
            approvalMode = conversationApprovalMode(updated) ?? mode
            approvalModeError = nil
        } catch {
            guard self.conversationID == conversationID else { return }
            approvalModeError = decisionErrorMessage(for: error)
        }
    }
}
