import Foundation

extension ChatSession {
    /// The answers typed on this pairing's notifications that are still
    /// waiting (task 461), from the same files the app's sender writes, or
    /// nil when this session keeps no files.
    var notificationReplyQueue: NotificationReplyQueue? {
        guard let root = cacheStore?.notificationRepliesDirectory else { return nil }
        let directory = root.appendingPathComponent(client.pendingChatScope(), isDirectory: true)
        return NotificationReplyQueue(store: NotificationReplyStore(directory: directory))
    }

    /// Shows this chat's queued notification replies as queued owner
    /// messages, "Waiting to send" while the chat is offline, so the owner
    /// sees the answer is on its way and does not type it again (which
    /// would be a second message under a new id, acted on twice). One
    /// whose send ended for good stays as a failed bubble with Try
    /// again and Dismiss until the owner acts (task 930), the trace a
    /// quiet foreground banner does not give; a delivered one was
    /// dropped from the shown set first, so it stays until the next load
    /// replaces it with the stored copy, which has the same id. Only
    /// local bubbles count as shown: a stored copy already on screen is
    /// history, which the cache keeps. Runs after every load, beside the
    /// journal's own bubbles.
    func restoreNotificationReplyBubbles() {
        let mine = { (entries: [QueuedNotificationReply]) in
            entries.filter { $0.conversationID == self.conversationID }
        }
        let waiting = mine(notificationReplyQueue?.pending() ?? [])
        let allFailed = notificationReplyQueue?.failed() ?? []
        orphanedFailedReplies = allFailed.filter { $0.conversationID != conversationID }
        let failed = mine(allFailed)
        let waitingIDs = Set(waiting.map(\.messageID))
        let failedIDs = Set(failed.map(\.messageID))
        let gone = shownNotificationReplyIDs.subtracting(waitingIDs.union(failedIDs))
        if !gone.isEmpty {
            transcript.messages.removeAll { gone.contains($0.id) && $0.runID == nil }
        }
        for reply in waiting + failed
        where !transcript.messages.contains(where: { $0.id == reply.messageID }) {
            transcript = queuingOwnerMessage(
                id: reply.messageID, text: reply.text, at: reply.queuedAt, in: transcript
            )
        }
        for index in transcript.messages.indices where transcript.messages[index].runID == nil {
            let id = transcript.messages[index].id
            if failedIDs.contains(id) {
                transcript.messages[index].runState = nil
                transcript.messages[index].failure =
                    String(localized: "Not sent", table: "Chat", bundle: .module)
                transcript.messages[index].notificationReplyFailed = true
            } else if waitingIDs.contains(id) {
                transcript.messages[index].runState = .queued
                transcript.messages[index].failure = nil
                transcript.messages[index].notificationReplyFailed = false
            }
        }
        let shownIDs = waitingIDs.union(failedIDs)
        shownNotificationReplyIDs = Set(
            transcript.messages.lazy.filter { shownIDs.contains($0.id) && $0.runID == nil }.map(\.id))
    }

    /// The app's reply sender changed the queue: show what still waits,
    /// keep the `delivered` ones on screen, and reload the chat when maxd
    /// may hold a reply that just landed.
    public func showNotificationReplies(delivered: Set<UUID> = []) {
        guard !isDiscarded else { return }
        shownNotificationReplyIDs.subtract(delivered)
        restoreNotificationReplyBubbles()
        refreshOpenChat()
    }

    /// Try again on a failed reply (task 930): the same entry and id go
    /// out once. Refused again it stays failed; unreachable it waits
    /// for the next drain. A second tap sends nothing.
    func retryNotificationReply(_ id: UUID) async {
        guard !retryingNotificationReplyIDs.contains(id), let queue = notificationReplyQueue,
            let failed = queue.failed().first(where: { $0.messageID == id && $0.conversationID == conversationID }),
            // Origin kept (task 936): only its own verified origin sends.
            notificationReplyOrigin.map({ $0() == failed.localOrigin && failed.localOrigin != nil })
                ?? (failed.localOrigin == nil),
            // The single claim (task 936), shared with drain.
            let claimToken = queue.claim(messageID: id)
        else { return }
        defer { queue.releaseClaim(messageID: id, token: claimToken) }
        guard let entry = queue.requeue(messageID: id) else { return }
        retryingNotificationReplyIDs.insert(id)
        defer { retryingNotificationReplyIDs.remove(id) }
        restoreNotificationReplyBubbles()
        do {
            if let send = notificationReplySend { try await send(entry) }
            else { try await sendNotificationReply(entry, with: client) }
        } catch {
            if notificationReplySendOutcome(for: error) == .refused { queue.markFailed(messageID: id) }
            restoreNotificationReplyBubbles()
            return
        }
        queue.remove(messageID: id)
        notificationReplyNotices.remove(messageID: id)
        if let index = transcript.messages.firstIndex(where: { $0.id == id }) {
            transcript.messages[index].failure = nil
            transcript.messages[index].notificationReplyFailed = false
        }
        shownNotificationReplyIDs.subtract([id])
        restoreNotificationReplyBubbles()
        refreshOpenChat()
    }

    /// Dismiss on a failed reply (task 930): entry, bubble, notice go.
    func dismissNotificationReply(_ id: UUID) {
        notificationReplyQueue?.remove(messageID: id)
        notificationReplyNotices.remove(messageID: id)
        restoreNotificationReplyBubbles()
    }
}
