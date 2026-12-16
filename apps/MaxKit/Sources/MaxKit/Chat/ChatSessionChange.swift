import Foundation

/// Live updates from the other device on `ChatSession` (task 134): the open
/// chat's change token, polled on the watch tick, and the reload a moved
/// token starts. Design: `docs/chat-live-updates.md`.
extension ChatSession {

    /// Whether this device is changing the open chat itself: following a
    /// reply stream or posting a message. Those changes move the token too,
    /// so no change poll runs meanwhile; the stream's end catches up once.
    var isBusyWithOwnChange: Bool { replyTask != nil || postTask != nil }

    /// One live-update poll of the open chat, on the watch tick and once on
    /// return to the foreground: fetch the change token and reload when it
    /// moved, so a message posted from another device, its typing state and
    /// its reply each show within one tick. No chat open, a lost engine, an
    /// engine without the route, a background app, this device's own
    /// stream or a discarded session polls nothing.
    /// Refreshes the open chat now, for a push about it that arrived
    /// while it is on screen (task 229): the same change poll the
    /// watch tick runs, so the finished reply appears in place.
    public func refreshOpenChat() {
        Task { await pollChangeOnce() }
    }

    func pollChangeOnce() async {
        guard !isDiscarded, engineServesChangeToken, isForegroundActive,
            connectionState == .live, !isReadOnly, !changePollInFlight,
            !isBusyWithOwnChange, let id = conversationID
        else { return }
        changePollInFlight = true
        defer { changePollInFlight = false }
        // A session discarded while the token was in flight asks for
        // nothing more: its transport may already be gone.
        guard let token = await fetchChangeToken(id: id), !isDiscarded, conversationID == id,
            !isBusyWithOwnChange
        else { return }
        let fetched = ChangeBaseline(conversationID: id, token: token)
        guard changeBaseline != fetched else { return }
        // Record the token before reloading: a change landing during the
        // reload then differs from it and reloads once more.
        changeBaseline = fetched
        guard let stored = await fetchStoredMessages(id: id) else { return }
        applyChangedMessages(stored)
    }

    /// The catch-up when a reply stream ends with nothing left to follow.
    /// A remote edit can retain the owner's id, replace its run and cut
    /// the tail without adding any rows. Reconcile that snapshot before
    /// accepting the token, but leave an equivalent streamed reply alone.
    func catchUpAfterStream(id: String) async {
        guard !isDiscarded, engineServesChangeToken, connectionState == .live,
            !isReadOnly, !changePollInFlight, !isBusyWithOwnChange,
            conversationID == id
        else { return }
        changePollInFlight = true
        defer { changePollInFlight = false }
        guard let token = await fetchChangeToken(id: id), !isBusyWithOwnChange,
            let stored = await fetchStoredMessages(id: id)
        else { return }
        let local = unacceptedMessageIDs
        var shown = transcript.messages
        if !local.isEmpty { shown.removeAll { local.contains($0.id) } }
        // A failed stream may leave a local partial answer with no stored
        // counterpart. It is not a deleted tail; still check its owner.
        if shown.count > stored.count, let last = shown.last, last.role == .assistant,
            last.runID == nil, last.id == transcript.completedReplyID {
            shown.removeLast()
        }
        if storedChatAddsToScreen(stored: stored, shown: shown) {
            applyChangedMessages(stored)
        }
        changeBaseline = ChangeBaseline(conversationID: id, token: token)
    }

    /// The open chat's change token, or nil when the fetch failed. A 404
    /// means the chat was deleted elsewhere; any other failure changes
    /// nothing here, because the version poll owns the connection state and
    /// the next tick retries.
    private func fetchChangeToken(id: String) async -> String? {
        let ticket = continuingTicket(for: id)
        do {
            let token = try await client.conversationChange(id: id).changeToken
            return applies(ticket) ? token : nil
        } catch {
            guard applies(ticket) else { return nil }
            if chatLoadFailure(for: error) == .gone {
                await leaveDeletedConversation(id)
            } else {
                chatCacheLogger.warning(
                    "Couldn't read the chat's change token: \(ownerFacingErrorText(for: error), privacy: .public)"
                )
            }
            return nil
        }
    }

    /// The open chat's stored messages for a reload, or nil when it cannot
    /// apply: the fetch failed, another chat opened, or this device started
    /// changing the chat meanwhile. Nil forgets the baseline, so the next
    /// poll reloads instead of waiting for another change.
    private func fetchStoredMessages(id: String) async -> [ChatMessage]? {
        let ticket = continuingTicket(for: id)
        // A post can start and finish during the read. Its newly accepted
        // message is not a tail removed by another device.
        let before = transcript.messages
        do {
            let stored = try await client.messages(conversationID: id)
            guard applies(ticket), !isBusyWithOwnChange, before == transcript.messages else {
                changeBaseline = nil
                return nil
            }
            return try chatMessages(from: stored)
        } catch {
            guard applies(ticket) else { return nil }
            changeBaseline = nil
            if chatLoadFailure(for: error) == .gone {
                await leaveDeletedConversation(id)
            } else {
                chatCacheLogger.warning(
                    "Couldn't reload the chat after it changed elsewhere: \(ownerFacingErrorText(for: error), privacy: .public)"
                )
            }
            return nil
        }
    }

    /// Shows the stored messages, restores the pending bubbles and follows a
    /// queued or running reply they brought in. An unchanged transcript is
    /// left alone, so the screen does not re-render for nothing.
    private func applyChangedMessages(_ stored: [ChatMessage]) {
        let reloaded = ChatTranscript.idle(messages: stored)
        if reloaded != transcript {
            transcript = reloaded
            restorePendingBubbles()
            writeCache()
        }
        followQueuedReplies()
    }

    /// The open chat no longer exists on maxd: it leaves the way every other
    /// deleted-elsewhere chat does (`leaveDeletedChat(id:)`): unsent text is
    /// recovered, the notice says why, and the newest remaining chat or a
    /// new one opens. The baseline is dropped so the next chat starts fresh.
    private func leaveDeletedConversation(_ id: String) async {
        guard conversationID == id else { return }
        changeBaseline = nil
        await leaveDeletedChat(id: id)
    }
}

/// The change token one chat last reloaded for.
struct ChangeBaseline: Equatable {
    let conversationID: String
    let token: String
}

/// Compare the ordered, accepted transcript in both directions. A streamed
/// reply has a local id and no run id: it stands for the saved reply only
/// under the same owner run and with the same text. Local presentation
/// state and timestamps need not match the stored copy.
func storedChatAddsToScreen(stored: [ChatMessage], shown: [ChatMessage]) -> Bool {
    guard stored.count == shown.count else { return true }
    var ownerRun: String?
    for (saved, visible) in zip(stored, shown) {
        guard saved.role == visible.role, saved.text == visible.text else { return true }
        if saved.role == .owner { ownerRun = saved.runID }
        if saved.id == visible.id && saved.runID == visible.runID { continue }
        guard saved.role == .assistant, let ownerRun, saved.runID == ownerRun,
            visible.runID == nil
        else { return true }
    }
    return false
}
