import Foundation

/// What a failed open of one conversation leaves on `ChatSession`, split
/// from `ChatSessionOpen.swift` so each file stays under the line limit.
extension ChatSession {

    /// What a failed open of `id` leaves, as `open(conversationID:)`
    /// describes it; nothing once another chat was selected. The failure
    /// is sorted as a reconnect reload's is: a rejected token and another
    /// API version take their own connection states at once, not at the
    /// next poll, and any other answer from maxd means it is reachable,
    /// so the chat it kept open is connected (task 356).
    func openFailed(_ error: any Error, id: String, ticket: ChatLoadTicket) async {
        guard applies(ticket) else {
            dropStaleLoad("chat open", failure: error)
            return
        }
        switch chatLoadFailure(for: error) {
        case .gone:
            await leaveDeletedChat(id: id)
            await leaveChatDeletedDuringSelection(after: error)
            return
        case .transient:
            // A deleted chat is not cached again.
            await applyConnectionSignal(
                .unreachable, error: error, saveCache: deletedWhileSelecting != conversationID
            )
        case .unauthorized:
            await applyConnectionSignal(.unauthorized, error: error, saveCache: true)
        case .updateNeeded(let side):
            await applyConnectionSignal(.updateNeeded(side), error: error, saveCache: true)
        case .persistent:
            await markReachedByAnswer()
        }
        guard applies(ticket) else {
            dropStaleLoad("chat open", failure: error)
            return
        }
        guard await !leaveChatDeletedDuringSelection(after: error) else { return }
        transcript = failingRun(with: ownerFacingErrorText(for: error), in: transcript)
        resumeOpenChat()
    }

    /// maxd answered a call with an error of its own: it is reachable, so
    /// the chat on screen is connected and writable. From a lost, stale
    /// or update-needed state the reachable transition runs first, with
    /// its reload; while that return is abandoned the state stays as it
    /// was and the next poll retries it. Already reachable (a start still
    /// in flight or one maxd failed), the connection turns live at once
    /// (task 356).
    private func markReachedByAnswer() async {
        if connectionState != .live {
            await applyConnectionSignal(.reachable, error: nil, saveCache: true)
        }
        guard connectionState == .live else { return }
        connection = .live
        cacheSavedAt = nil
        lastConnectionError = nil
        lastUnreachableReason = nil
        markReached(at: .now)
    }

    /// Leaves the open chat when it was deleted while a selection was in
    /// flight and the latest selection just failed, and returns whether it
    /// did. The record outlives a newer selection and acts only while it
    /// names the open chat; the reopen after a delete clears it.
    @discardableResult
    private func leaveChatDeletedDuringSelection(after error: any Error) async -> Bool {
        guard let deleted = deletedWhileSelecting, deleted == conversationID else { return false }
        chatCacheLogger.warning(
            "Couldn't open the chat selected after the open one was deleted: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
        await reopenAfterDelete()
        return true
    }
}
