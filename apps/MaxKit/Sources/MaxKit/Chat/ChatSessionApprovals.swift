import Foundation

/// The words a chat approval card shows when its decision fails, never
/// maxd's own English detail. A 409 means it was already decided (on
/// another device, or it timed out); anything else is the owner-facing
/// sentence for the failure.
func approvalDecisionErrorText(for error: Error) -> String {
    if error is DeviceProofFailure {
        return looseningFailureText(for: error, locale: .current)
    }
    if let clientError = error as? MaxClientError, case .http(409, _) = clientError {
        return String(localized: "This approval is no longer pending.", table: "Chat", bundle: .module)
    }
    return ownerFacingErrorText(for: error)
}

/// Approval decisions and the approval mode on `ChatSession`.
extension ChatSession {

    /// Sends the owner's decision for one pending approval. The card shows
    /// the final state on success, and says so in the owner's language when
    /// the approval is no longer pending.
    public func decideApproval(
        id: String, allow: Bool, alwaysAllowSite: Bool = false
    ) async {
        guard let approval = transcript.approvals.first(where: { $0.id == id }),
            approval.status == .pending, !approval.isDeciding
        else { return }
        // The rule is stored only for the offer this card carries; a
        // stale always-allow on a card without one is a plain allow.
        let offered = alwaysAllowSite && allow ? approval.alwaysAllowSite : nil
        transcript = decidingApproval(id: id, in: transcript)
        do {
            // The decision field rides only behind the engine's
            // `always_allow_site` feature (task 246); reading the
            // version answer here keeps an older engine from ever
            // receiving the key, and without the feature the choice
            // falls back to a plain allow instead of a bound signature
            // the engine would refuse.
            let engine = offered == nil ? nil : try await client.serverInfo()
            let site = engine?.supports(.alwaysAllowSite) == true ? offered : nil
            let decided = try await proofFlow.deciding(
                approvalID: id,
                allow: allow,
                alwaysAllowSite: site,
                reason: site.map(alwaysAllowSiteReason) ?? approvalDecisionReason(),
                send: { [client] proof in
                    try await client.decideApproval(
                        id: id, allow: allow, proof: proof,
                        alwaysAllowSite: site != nil, engine: engine
                    )
                }
            )
            removeApprovalDecisionFailureNotice(approvalID: id)
            removeQueuedApprovalDecision(approvalID: id)
            transcript = decidedApproval(decided, in: transcript)
        } catch {
            transcript = failingApprovalDecision(
                id: id, message: approvalDecisionErrorText(for: error), in: transcript
            )
        }
    }

    /// Sets how risky actions run in the open conversation. The mode updates
    /// from the conversation maxd answers with; a failure keeps the old mode
    /// and shows as `approvalModeError` by the switch. In a new chat the
    /// owner has not sent in yet, this creates its conversation first, so
    /// the choice applies to the first message.
    ///
    /// Switching an existing chat from Ask Risky to Full Auto loosens it,
    /// so the change is signed first (`docs/device-proof.md` section 4):
    /// a challenge, a Face ID or Touch ID prompt with no passcode
    /// fallback, then the PATCH with the proof, retried once on a 403
    /// `needs_device_proof`. Tightening, and a chat created by this very
    /// switch, send no proof.
    public func setApprovalMode(_ mode: ApprovalMode) async {
        guard approvalMode != mode else { return }
        let previous = approvalMode
        // The ticket is the one staleness rule: the switch applies only
        // while its chat is still the open one under the same selection.
        // It is re-issued for the created conversation once there is one,
        // under the same generation.
        var ticket = continuingTicket()
        do {
            // Nil: another chat was selected while this one's conversation
            // was created, so the switch has no chat left to change.
            guard let conversationID = try await ensureConversationID() else { return }
            ticket = continuingTicket(for: conversationID)
            let updated: ConversationOut
            if let previous, approvalModeIsLoosening(from: previous, to: mode) {
                updated = try await proofFlow.loosening(
                    target: .conversation(id: conversationID),
                    purpose: .conversationMode,
                    old: previous.rawValue,
                    new: mode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Allow this chat to run risky actions without asking", table: "Chat",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.setApprovalMode(
                            conversationID: conversationID, mode: mode, proof: proof
                        )
                    }
                )
            } else {
                updated = try await client.setApprovalMode(
                    conversationID: conversationID, mode: mode, proof: nil
                )
            }
            guard applies(ticket) else {
                dropStaleLoad("approval mode change", failure: nil)
                return
            }
            approvalMode = conversationApprovalMode(updated) ?? mode
            approvalModeError = nil
        } catch {
            // Only the chat the switch was for shows its failure: another
            // chat opened meanwhile keeps its own mode and its own state.
            guard applies(ticket) else {
                dropStaleLoad("approval mode change", failure: error)
                return
            }
            approvalModeError = looseningFailureText(for: error, locale: .current)
        }
    }
}
