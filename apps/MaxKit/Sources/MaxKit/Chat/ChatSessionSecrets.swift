import Foundation

/// The words a secret card shows when its save or cancel fails, never
/// maxd's own English detail. A 409 means it already settled (on
/// another device, or it timed out); a 503 means the vault on the Mac
/// cannot take the value yet and the card stays pending.
func secretDecisionErrorText(for error: Error) -> String {
    if error is DeviceProofFailure {
        return looseningFailureText(for: error, locale: .current)
    }
    if let clientError = error as? MaxClientError, case .http(let status, _) = clientError {
        if status == 409 {
            return String(
                localized: "This request is no longer pending.", table: "Chat", bundle: .module)
        }
        if status == 503 {
            return String(
                localized: "The vault on your Mac cannot take this yet.", table: "Chat", bundle: .module)
        }
    }
    return ownerFacingErrorText(for: error)
}

/// Secret-card saves and cancels on `ChatSession`. The value passes
/// through `saveSecret` into the one signed request and is kept
/// nowhere: not in the transcript, not in the session, not in a log.
extension ChatSession {

    /// Sends the owner's value to the vault on the Mac. The card shows
    /// the saved state on success; on failure it stays pending with
    /// the reason, and its field is already cleared, so a retry means
    /// typing the value again rather than the app holding it.
    public func saveSecret(id: String, value: String) async {
        guard let request = transcript.secretRequests.first(where: { $0.id == id }),
            request.status == .pending, !request.isDeciding, !value.isEmpty
        else { return }
        transcript = decidingSecret(id: id, in: transcript)
        do {
            let saved = try await proofFlow.saving(
                requestID: id,
                reason: secretSaveReason(),
                send: { [client] proof in
                    try await client.saveSecret(id: id, value: value, proof: proof)
                }
            )
            transcript = decidedSecret(saved, in: transcript)
        } catch {
            transcript = failingSecretDecision(
                id: id, message: secretDecisionErrorText(for: error), in: transcript
            )
        }
    }

    /// Cancels one pending card. Tightening: no proof, no prompt.
    public func cancelSecret(id: String) async {
        guard let request = transcript.secretRequests.first(where: { $0.id == id }),
            request.status == .pending, !request.isDeciding
        else { return }
        transcript = decidingSecret(id: id, in: transcript)
        do {
            let cancelled = try await client.cancelSecret(id: id)
            transcript = decidedSecret(cancelled, in: transcript)
        } catch {
            transcript = failingSecretDecision(
                id: id, message: secretDecisionErrorText(for: error), in: transcript
            )
        }
    }

    /// Whether the transcript's pending card is on screen right now.
    public var pendingCardVisible: Bool {
        guard let pending = transcript.pendingCard else { return false }
        return visiblePendingCards.contains(pending)
    }

    /// The chat screen reports a pending card entering or leaving the
    /// viewport. A card leaving only clears its own mark, so another
    /// pending card already in view keeps its caption hidden.
    public func pendingCardVisibilityChanged(_ card: PendingChatCard, visible: Bool) {
        if visible {
            visiblePendingCards.insert(card)
        } else {
            visiblePendingCards.remove(card)
        }
    }

    /// The waiting caption was tapped: the chat screen scrolls the
    /// pending card into view.
    public func scrollToPendingCard() {
        pendingCardScrollRequests += 1
    }
}
