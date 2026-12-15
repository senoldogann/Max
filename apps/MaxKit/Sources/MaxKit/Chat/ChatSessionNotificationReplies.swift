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
    /// would be a second message under a new id, acted on twice). A bubble
    /// whose reply left the queue without a run (refused or expired) goes;
    /// a delivered one was dropped from the shown set first, so it stays
    /// until the next load replaces it with the stored copy, which has the
    /// same id. Only local bubbles count as shown: a stored copy already
    /// on screen is history, which the cache keeps. Runs after every load,
    /// beside the journal's own bubbles.
    func restoreNotificationReplyBubbles() {
        let waiting = conversationID.flatMap { id in
            notificationReplyQueue?.pending().filter { $0.conversationID == id }
        } ?? []
        let waitingIDs = Set(waiting.map(\.messageID))
        let gone = shownNotificationReplyIDs.subtracting(waitingIDs)
        if !gone.isEmpty {
            transcript.messages.removeAll { gone.contains($0.id) && $0.runID == nil }
        }
        for reply in waiting where !transcript.messages.contains(where: { $0.id == reply.messageID }) {
            transcript = queuingOwnerMessage(
                id: reply.messageID, text: reply.text, at: reply.queuedAt, in: transcript
            )
        }
        shownNotificationReplyIDs = Set(
            transcript.messages.lazy.filter { waitingIDs.contains($0.id) && $0.runID == nil }.map(\.id)
        )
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
}
