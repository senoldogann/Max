import Foundation

/// The transcript after an approval is asked, decided or
/// resolved, split out of `ChatTranscript.swift` for the
/// 400-line rule.

/// The transcript after Max asked to do something risky. A request the
/// transcript already holds is not added twice, so a resumed stream that
/// replays the event leaves one card.
public func requestingApproval(
    _ request: ApprovalRequestedEvent, in transcript: ChatTranscript
) -> ChatTranscript {
    var next = transcript
    guard !next.approvals.contains(where: { $0.id == request.id }) else { return next }
    next.approvals.append(
        ChatApproval(
            id: request.id,
            category: request.category,
            categories: request.categories,
            summary: request.summary,
            titleKey: request.titleKey,
            titleArgs: request.titleArgs,
            icon: request.icon,
            details: request.details,
            fullText: request.fullText,
            scopeOffered: request.scopeOffered,
            askReason: request.askReason,
            alwaysAllowSite: request.alwaysAllowSite,
            status: .pending,
            afterMessageID: lastVisibleMessageBeforeReply(in: next),
            isDeciding: false,
            decisionError: nil
        )
    )
    return next
}

/// The transcript after an approval was allowed, denied or expired.
public func resolvingApproval(
    id: String, status: ApprovalResolution, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingApproval(id: id, in: transcript) { approval in
        approval.status = ApprovalStatus(status)
        approval.isDeciding = false
        approval.decisionError = nil
    }
}

/// The transcript while the owner's decision for one approval is being sent.
public func decidingApproval(id: String, in transcript: ChatTranscript) -> ChatTranscript {
    updatingApproval(id: id, in: transcript) { approval in
        approval.isDeciding = true
        approval.decisionError = nil
    }
}

/// The transcript after maxd accepted the owner's decision.
public func decidedApproval(
    _ decided: Approval, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingApproval(id: decided.id, in: transcript) { approval in
        approval.status = decided.status
        approval.isDeciding = false
        approval.decisionError = nil
    }
}

/// The transcript after sending the owner's decision failed. A card that
/// already resolved through the event stream keeps its final state and
/// shows no error.
public func failingApprovalDecision(
    id: String, message: String, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingApproval(id: id, in: transcript) { approval in
        approval.isDeciding = false
        if approval.status == .pending {
            approval.decisionError = message
        }
    }
}

private func updatingApproval(
    id: String, in transcript: ChatTranscript, change: (inout ChatApproval) -> Void
) -> ChatTranscript {
    guard let index = transcript.approvals.firstIndex(where: { $0.id == id }) else {
        return transcript
    }
    var next = transcript
    change(&next.approvals[index])
    return next
}
