import Foundation

/// Writing while maxd is unreachable.
///
/// A message written offline is journaled like any other (`PendingChatStore`)
/// in phase `.waiting`: nothing was posted, so there is nothing to replay
/// twice. The queue posts it, oldest first, with its own id as the message
/// id once the connection watch sees maxd again; the engine's PUT is
/// idempotent on that id, so a drop during the post replays the same entry
/// and never makes a second message. The design note is
/// `docs/architecture/apps/offline-composer.md`, "Writing while Max is unreachable".

/// Whether the composer takes text while maxd cannot be reached.
///
/// Only a lost connection to a chat that already exists: a new chat has no
/// conversation yet and creating one needs maxd, and a rejected token or
/// another API version will not accept the post when the connection
/// returns, so those keep the composer off.
func mayComposeOffline(connectionState: ChatConnectionState, conversationID: String?) -> Bool {
    conversationID != nil && connectionState == .lost
}

/// The line under a queued owner message.
enum QueuedCaption: Equatable {
    /// Posted, or being posted: the engine holds it behind a running reply.
    case waitingInLine
    /// Not posted yet because maxd cannot be reached.
    case waitingToSend
}

/// The caption of one message, or nil when it needs none. A queued message
/// with no run was never accepted by maxd; while the chat is read-only it is
/// waiting for the connection, not for the reply ahead of it.
func queuedCaption(runState: ChatRunState?, runID: String?, isOffline: Bool) -> QueuedCaption? {
    guard runState == .queued else { return nil }
    return runID == nil && isOffline ? .waitingToSend : .waitingInLine
}

/// The date a new journal entry gets: now, but never at or before the
/// newest entry already queued. The journal on disk is read back by
/// (date, id), so two messages written in the same clock tick must still
/// come back, and post, in the order they were written.
func orderedJournalDate(now: Date, after newest: Date?) -> Date {
    guard let newest else { return now }
    return max(now, newest.addingTimeInterval(0.001))
}
