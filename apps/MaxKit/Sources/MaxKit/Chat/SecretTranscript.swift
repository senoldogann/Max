import Foundation

/// One secret card in the transcript: what Max asked for, and where it
/// stands. The typed value is never part of this value: it lives only
/// in the card's secure field until the save is sent, then it is gone.
public struct ChatSecretRequest: Identifiable, Equatable, Sendable {
    public var id: String
    public var label: String
    public var reason: String
    /// The site or service that asked, as Max named it. Untrusted text,
    /// shown verbatim so the owner can tell who is asking.
    public var site: String
    public var kind: SecretKind
    public var status: SecretRequestStatus
    /// Anchors the card under the message that was last when Max asked,
    /// like an approval card. Nil only when no message preceded it.
    public var afterMessageID: UUID?
    /// A save or cancel call for this card is in flight.
    public var isDeciding: Bool
    /// Why the last save or cancel failed, shown while the card is pending.
    public var decisionError: String?

    public init(
        id: String,
        label: String,
        reason: String,
        site: String,
        kind: SecretKind,
        status: SecretRequestStatus,
        afterMessageID: UUID?,
        isDeciding: Bool,
        decisionError: String?
    ) {
        self.id = id
        self.label = label
        self.reason = reason
        self.site = site
        self.kind = kind
        self.status = status
        self.afterMessageID = afterMessageID
        self.isDeciding = isDeciding
        self.decisionError = decisionError
    }
}

/// The transcript after Max asked for a secret. A request the
/// transcript already holds is not added twice, so a resumed stream
/// that replays the event leaves one card, and its field is never
/// pre-filled: the card starts empty every time it appears.
public func requestingSecret(
    _ request: SecretRequestedEvent, in transcript: ChatTranscript
) -> ChatTranscript {
    var next = transcript
    guard !next.secretRequests.contains(where: { $0.id == request.id }) else { return next }
    next.secretRequests.append(
        ChatSecretRequest(
            id: request.id,
            label: request.label,
            reason: request.reason,
            site: request.site,
            kind: request.kind,
            status: .pending,
            afterMessageID: lastVisibleMessageBeforeReply(in: next),
            isDeciding: false,
            decisionError: nil
        )
    )
    return next
}

/// The transcript after a secret card was saved, cancelled or expired.
public func resolvingSecret(
    id: String, status: SecretRequestStatus, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingSecret(id: id, in: transcript) { request in
        // The run can expire first while an admitted Save still reaches the vault.
        guard request.status != .saved || status != .expired else { return }
        request.status = status
        request.isDeciding = false
        request.decisionError = nil
    }
}

/// The transcript while the owner's save or cancel is being sent.
public func decidingSecret(id: String, in transcript: ChatTranscript) -> ChatTranscript {
    updatingSecret(id: id, in: transcript) { request in
        request.isDeciding = true
        request.decisionError = nil
    }
}

/// The transcript after maxd accepted the save or the cancel.
public func decidedSecret(
    _ decided: SecretRequest, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingSecret(id: decided.id, in: transcript) { request in
        request.status = decided.status
        request.isDeciding = false
        request.decisionError = nil
    }
}

/// The transcript after sending the save or cancel failed. A card that
/// already resolved through the event stream keeps its final state and
/// shows no error.
public func failingSecretDecision(
    id: String, message: String, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingSecret(id: id, in: transcript) { request in
        request.isDeciding = false
        if request.status == .pending {
            request.decisionError = message
        }
    }
}

private func updatingSecret(
    id: String, in transcript: ChatTranscript, change: (inout ChatSecretRequest) -> Void
) -> ChatTranscript {
    guard let index = transcript.secretRequests.firstIndex(where: { $0.id == id }) else {
        return transcript
    }
    var next = transcript
    change(&next.secretRequests[index])
    return next
}
