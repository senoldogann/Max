import Foundation

/// Leaving a chat maxd no longer has, and the notice that says why. The
/// leaving itself is `conversationWasDeleted(id:)`, the path the drawers'
/// delete takes, except where the owner's unsent text must survive it.
extension ChatSession {

    /// The owner dismissed the notice.
    public func dismissNotice() {
        notice = nil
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

    /// What the drawer's root does once `SideChatList.delete(id:)` answered,
    /// and whether the chat left so the list reloads. The mark stays when no
    /// answer came: maxd may have deleted the chat after all, so its later
    /// 404 is this device's own delete, and a device that timed out does not
    /// offer its unsent text back as if another device had deleted it
    /// (task 379, item 3).
    @discardableResult
    public func deletionEnded(id: String, outcome: SideChatDelete) async -> Bool {
        switch outcome {
        case .deleted:
            await conversationWasDeleted(id: id)
            return true
        case .unknown:
            return false
        case .kept:
            deletionFailed(id: id)
            return false
        }
    }

    /// Drops a deleted chat from the cache and the queue, journal included.
    func forgetDeletedConversation(id: String) {
        forgetCachedConversation(id: id)
        dropPendingPosts(conversationID: id)
    }

    /// A chat is gone on maxd. A discarded session does nothing: the live
    /// session that replaced it owns the journal and the screen.
    ///
    /// - The drawer of this device is deleting it: the drawer's own path.
    /// - It had unsent text: that text, oldest first, goes into the message
    ///   field after the draft already there, its journal entries stay
    ///   marked recovered, and a new chat opens, so text written for the
    ///   deleted chat is never sent into another one by reflex. The notice
    ///   says where the text is, and whether the deleted chat was open.
    /// - It is the chat being opened while another one is open: that one
    ///   stays, with the notice.
    /// - It is the open chat, or the one opening with none open: the
    ///   drawers' path opens the newest remaining chat, or a new one, with
    ///   the notice.
    /// - A chat the owner already left only leaves the cache and the queue.
    func leaveDeletedChat(id: String) async {
        guard !isDiscarded else { return }
        if conversationsDeletedHere.contains(id) {
            await conversationWasDeleted(id: id)
            return
        }
        let wasOpen = (selectingConversationID ?? conversationID) == id
        if recoverUnsentText(of: id) {
            forgetCachedConversation(id: id)
            notice = wasOpen ? .chatDeletedElsewhereWithUnsentText : .writtenChatDeletedElsewhere
            startNewConversation()
            return
        }
        if selectingConversationID == id, let open = conversationID, open != id {
            forgetDeletedConversation(id: id)
            notice = .chatDeletedElsewhere
            return
        }
        if wasOpen {
            notice = .chatDeletedElsewhere
        }
        await conversationWasDeleted(id: id)
    }

    /// Loads the chat a reply stream belonged to, after maxd said the run
    /// is gone, and leaves the chat if it went with the run. Returns
    /// whether it was left. Nothing changes once another chat is open or
    /// another reply is followed, nor on any other failure.
    func leaveChatIfGone(id: String, generation: UUID, ticket: ChatLoadTicket) async -> Bool {
        do {
            _ = try await client.messages(conversationID: id)
            return false
        } catch {
            guard applies(ticket), replyGeneration == generation,
                chatLoadFailure(for: error) == .gone
            else { return false }
            await leaveDeletedChat(id: id)
            return true
        }
    }
}

extension ChatSession {
    /// Deletes a conversation this session created for a chat the owner
    /// already left, so it never shows as an empty row in the drawer. A
    /// delete that fails is logged and left: the empty chat stays, and the
    /// chat open now shows no failure for a chat it never opened.
    func deleteOrphanConversation(id: String) async {
        do {
            try await client.deleteConversation(id: id)
        } catch {
            let reason = ownerFacingErrorText(for: error)
            chatCacheLogger.warning(
                "Couldn't delete the orphan conversation: \(reason, privacy: .public)"
            )
        }
    }
}
