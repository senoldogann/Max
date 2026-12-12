import Foundation

/// Leaving a chat maxd no longer has, and the notice and retry state that
/// go with a chat that cannot be loaded. The leaving itself is
/// `conversationWasDeleted(id:)`, the path the drawers' delete takes.
extension ChatSession {

    /// The owner dismissed the notice.
    public func dismissNotice() {
        notice = nil
    }

    /// Shows a notice carried over from the session this one replaced, as
    /// a reconnect does with the draft.
    public func showNotice(_ notice: ChatSessionNotice) {
        self.notice = notice
    }

    /// "Try again" for a chat whose reload stopped retrying: opens it again.
    public func retryUnloadableChat() async {
        guard let id = conversationID else { return }
        await open(conversationID: id)
    }

    /// Forgets the failures counted for the open chat's reload, after a
    /// load that succeeded or once another chat is open.
    func forgetLoadFailures() {
        reloadFailures = nil
        unloadableChatError = nil
    }

    /// A chat is gone on maxd. It leaves through the drawers' delete path,
    /// which forgets its cache and its unsent messages and, when it is the
    /// open chat or the one opening, opens the newest remaining chat or a
    /// new one; the notice then says why, once. A chat the owner already
    /// left only leaves the cache and the queue, and shows no notice.
    func leaveDeletedChat(id: String) async {
        if (selectingConversationID ?? conversationID) == id {
            notice = .chatDeletedElsewhere
        }
        await conversationWasDeleted(id: id)
    }

    /// Loads the chat a reply stream belonged to, after maxd said the run
    /// is gone, and leaves the chat if it went with the run. Returns
    /// whether it was left. Nothing changes once another chat is open or
    /// another reply is followed, nor on any other failure.
    func leaveChatIfGone(id: String, generation: UUID) async -> Bool {
        do {
            _ = try await client.messages(conversationID: id)
            return false
        } catch {
            guard conversationID == id, replyGeneration == generation,
                chatLoadFailure(for: error) == .gone
            else { return false }
            await leaveDeletedChat(id: id)
            return true
        }
    }
}
