import Foundation

/// Leaving a chat maxd no longer has, and the notice that says why. The
/// leaving itself is `conversationWasDeleted(id:)`, the path the drawers'
/// delete takes, except where the owner's unsent text must survive it.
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

    /// The drawer is about to delete this chat on maxd. A 404 for it from
    /// now on is this device's own delete: no notice blames another device,
    /// and its unsent messages are dropped as a drawer delete drops them.
    public func deletionStarted(id: String) {
        conversationsDeletedHere.insert(id)
    }

    /// maxd refused the drawer's delete of this chat: a later 404 for it is
    /// again a deletion on another device.
    public func deletionFailed(id: String) {
        conversationsDeletedHere.remove(id)
    }

    /// Drops a deleted chat from the cache and the queue, journal included.
    func forgetDeletedConversation(id: String) {
        forgetCachedConversation(id: id)
        dropPendingPosts(conversationID: id)
    }

    /// A chat is gone on maxd.
    ///
    /// - The drawer of this device is deleting it: the drawer's own path.
    /// - It had unsent text: that text, oldest first, goes into the message
    ///   field after the draft already there, and a new chat opens, so text
    ///   written for the deleted chat is never sent into another one by
    ///   reflex. The notice says where the text is.
    /// - It is the chat being opened while another one is open: that one
    ///   stays, with the notice.
    /// - It is the open chat, or the one opening with none open: the
    ///   drawers' path opens the newest remaining chat, or a new one, with
    ///   the notice.
    /// - A chat the owner already left only leaves the cache and the queue.
    func leaveDeletedChat(id: String) async {
        if conversationsDeletedHere.contains(id) {
            await conversationWasDeleted(id: id)
            return
        }
        if let unsent = unsentText(of: id, posts: posts, underReview: retryPost) {
            restoreDraft(draftAppending(unsent, to: draft), dictated: false)
            forgetDeletedConversation(id: id)
            notice = .chatDeletedElsewhereWithUnsentText
            startNewConversation()
            return
        }
        let isOpening = selectingConversationID == id
        if isOpening, let open = conversationID, open != id {
            forgetDeletedConversation(id: id)
            notice = .chatDeletedElsewhere
            return
        }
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

/// The text of one chat's unsent messages, oldest first, separated by a
/// blank line; nil when there is none. The message under review is left
/// out: its text is in the draft already.
func unsentText(
    of conversationID: String, posts: [PendingChatSend], underReview: PendingChatSend?
) -> String? {
    let texts = posts
        .filter { $0.conversationID == conversationID && $0.id != underReview?.id }
        .sorted { $0.date < $1.date }
        .map(\.text)
    return texts.isEmpty ? nil : texts.joined(separator: "\n\n")
}

/// The draft with recovered text after it, a blank line between them.
func draftAppending(_ text: String, to draft: String) -> String {
    draft.isEmpty ? text : draft + "\n\n" + text
}
