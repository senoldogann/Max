import Foundation

/// What a chat session hands to the session a root replaces it with, as
/// `ChatSession.handover()` decides it: the draft, the notice not shown
/// yet, whether the owner was on a new conversation, which recovered
/// entries the draft holds and which it already acknowledged, and the
/// chats this device is deleting.
public struct ChatSessionHandover: Equatable, Sendable {
    public let draft: String
    public let draftIsDictated: Bool
    public let notice: ChatSessionNotice?
    public let isOnNewConversation: Bool
    let draftRecoveredIDs: Set<UUID>
    let acknowledgedRecoveredIDs: Set<UUID>
    let conversationsDeletedHere: Set<String>
}

extension ChatSession {

    /// What this session hands to the session replacing it. The one place
    /// that decides it; both roots call it, then `prepare(replacing:)`
    /// before the new session starts and `finish(replacing:)` after.
    public func handover() -> ChatSessionHandover {
        ChatSessionHandover(
            draft: draft, draftIsDictated: draftIsDictated, notice: notice,
            isOnNewConversation: conversationID == nil && landedOnNewConversation,
            draftRecoveredIDs: draftRecoveredIDs, acknowledgedRecoveredIDs: acknowledgedRecoveredIDs,
            conversationsDeletedHere: conversationsDeletedHere
        )
    }

    /// Before this session's start: an owner who was on a new chat stays
    /// on one, so the start never opens the newest chat first; the entries
    /// the old draft holds are not recovered a second time, nor
    /// acknowledged before `finish(replacing:)` shows their text; and the
    /// chats this device is deleting stay marked.
    public func prepare(replacing handover: ChatSessionHandover) {
        preparedHandover = handover
        startsOnNewConversation = handover.isOnNewConversation
        handedOverRecoveredIDs = handover.draftRecoveredIDs
        conversationsDeletedHere.formUnion(handover.conversationsDeletedHere)
    }

    /// After this session's start, with what the replaced session hands
    /// over now: on the Mac it stayed on screen during the start, so this
    /// can differ from what `prepare(replacing:)` was given.
    ///
    /// - The chats it began deleting meanwhile stay marked.
    /// - A new chat it went to meanwhile, pressed or landed on, is where
    ///   this session goes too.
    /// - The old draft comes first, then any text this start recovered
    ///   itself, without the entries the old session also recovered: both
    ///   sessions may have seen the same 404 for them. Those its draft
    ///   still holds are in it; those the owner sent or cleared there
    ///   meanwhile leave this session's journal too.
    /// - The notice the old session had not shown, unless the start set
    ///   its own for text the old session did not recover.
    public func finish(replacing handover: ChatSessionHandover) {
        conversationsDeletedHere.formUnion(handover.conversationsDeletedHere)
        if handover.isOnNewConversation, preparedHandover?.isOnNewConversation != true,
            (selectingConversationID ?? conversationID) != nil {
            startNewConversation()
        }
        let alsoRecovered = draftRecoveredIDs.intersection(
            handover.draftRecoveredIDs.union(handover.acknowledgedRecoveredIDs)
        )
        // A start that recovered only what the old session recovered too
        // leaves the notice to the old session, which offered that text.
        let ownNotice = !alsoRecovered.isEmpty && alsoRecovered == draftRecoveredIDs ? nil : notice
        mergeDraft(of: handover, without: alsoRecovered)
        for id in alsoRecovered.intersection(handover.acknowledgedRecoveredIDs) {
            acknowledgePending(id)
        }
        draftRecoveredIDs.subtract(handover.acknowledgedRecoveredIDs)
        draftRecoveredIDs.formUnion(handover.draftRecoveredIDs)
        handedOverRecoveredIDs = []
        notice = ownNotice ?? handover.notice
    }

    /// The old draft first, then this session's own draft without the
    /// texts of `alsoRecovered`, oldest first.
    private func mergeDraft(of handover: ChatSessionHandover, without alsoRecovered: Set<UUID>) {
        let repeated = posts.filter { alsoRecovered.contains($0.id) }.sorted { $0.date < $1.date }.map(\.text)
        let startedWith = draftRemoving(repeated, from: draft)
        if !handover.draft.isEmpty || startedWith != draft {
            restoreDraft(
                startedWith.isEmpty ? handover.draft : draftAppending(startedWith, to: handover.draft),
                dictated: startedWith.isEmpty && handover.draftIsDictated
            )
        }
    }
}

/// The draft without each text, once, as `draftAppending(_:to:)` joined
/// it: a whole part between blank lines, the blank line going with it.
func draftRemoving(_ texts: [String], from draft: String) -> String {
    texts.reduce(draft) { current, text in
        let separator = "\n\n"
        if current == text { return "" }
        if current.hasPrefix(text + separator) { return String(current.dropFirst(text.count + separator.count)) }
        if let range = current.range(of: separator + text + separator) {
            return current.replacingCharacters(in: range, with: separator)
        }
        if current.hasSuffix(separator + text) { return String(current.dropLast(text.count + separator.count)) }
        return current
    }
}
