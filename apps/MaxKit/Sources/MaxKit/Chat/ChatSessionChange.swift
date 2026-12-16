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
    /// The stream's own run moved the token, so the token read here becomes
    /// the baseline, and the transcript is replaced only when the stored
    /// chat holds a message the screen lacks, such as one the other device
    /// queued meanwhile. The streamed reply otherwise stays as it is,
    /// instead of being swapped for its stored copy after every reply.
    func catchUpAfterStream(id: String) async {
        guard !isDiscarded, engineServesChangeToken, connectionState == .live,
            !isReadOnly, !changePollInFlight, !isBusyWithOwnChange,
            conversationID == id
        else { return }
        changePollInFlight = true
        defer { changePollInFlight = false }
        guard let token = await fetchChangeToken(id: id), !isDiscarded, conversationID == id else { return }
        changeBaseline = ChangeBaseline(conversationID: id, token: token)
        guard let stored = await fetchStoredMessages(id: id),
            storedChatAddsToScreen(stored: stored, shown: transcript.messages)
        else { return }
        applyChangedMessages(stored)
    }

    /// The open chat's change token, or nil when the fetch failed. A 404
    /// means the chat was deleted elsewhere; any other failure changes
    /// nothing here, because the version poll owns the connection state and
    /// the next tick retries.
    private func fetchChangeToken(id: String) async -> String? {
        do {
            return try await client.conversationChange(id: id).changeToken
        } catch {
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
        do {
            let stored = try await client.messages(conversationID: id).map(chatMessage(from:))
            guard !isDiscarded, conversationID == id, !isBusyWithOwnChange else {
                changeBaseline = nil
                return nil
            }
            return stored
        } catch {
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

/// Whether the stored chat holds a message the screen does not show: an
/// owner message it lacks, or a reply to a run it shows no reply for. A
/// streamed reply has its own id on screen, so a stored reply to a run the
/// screen already answered is not new.
func storedChatAddsToScreen(stored: [ChatMessage], shown: [ChatMessage]) -> Bool {
    let shownIDs = Set(shown.map(\.id))
    return stored.contains { message in
        guard !shownIDs.contains(message.id) else { return false }
        guard message.role == .assistant, let runID = message.runID else { return true }
        return !showsReply(toRun: runID, in: shown)
    }
}

/// Whether the screen shows a reply to this run: an assistant message
/// after the owner message that started it, before the next owner message.
func showsReply(toRun runID: String, in shown: [ChatMessage]) -> Bool {
    guard let owner = shown.firstIndex(where: { $0.role == .owner && $0.runID == runID })
    else { return false }
    let rest = shown[(owner + 1)...]
    let end = rest.firstIndex(where: { $0.role == .owner }) ?? shown.endIndex
    return shown[(owner + 1)..<end].contains { $0.role == .assistant }
}
