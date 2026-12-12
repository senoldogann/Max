import Foundation

/// What a chat session hands to the session a root replaces it with, as
/// `ChatSession.handover()` decides it: the draft, the notice not shown
/// yet, whether the owner was on a new conversation, which recovered
/// entries the draft holds, and the chats this device is deleting.
public struct ChatSessionHandover: Equatable, Sendable {
    public let draft: String
    public let draftIsDictated: Bool
    public let notice: ChatSessionNotice?
    public let isOnNewConversation: Bool
    let draftRecoveredIDs: Set<UUID>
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
            draftRecoveredIDs: draftRecoveredIDs, conversationsDeletedHere: conversationsDeletedHere
        )
    }

    /// Before this session's start: an owner who was on a new chat stays
    /// on one, so the start never opens the newest chat first; the entries
    /// the old draft holds are not recovered a second time; and the chats
    /// this device is deleting stay marked.
    public func prepare(replacing handover: ChatSessionHandover) {
        startsOnNewConversation = handover.isOnNewConversation
        draftRecoveredIDs.formUnion(handover.draftRecoveredIDs)
        conversationsDeletedHere.formUnion(handover.conversationsDeletedHere)
    }

    /// After this session's start: the old draft, first, with any text the
    /// start recovered itself after it, and the notice the old session had
    /// not shown, unless the start set its own.
    public func finish(replacing handover: ChatSessionHandover) {
        if !handover.draft.isEmpty {
            let startedWith = draft
            restoreDraft(
                startedWith.isEmpty ? handover.draft : draftAppending(startedWith, to: handover.draft),
                dictated: startedWith.isEmpty && handover.draftIsDictated
            )
        }
        draftRecoveredIDs.formUnion(handover.draftRecoveredIDs)
        if notice == nil, let carried = handover.notice {
            notice = carried
        }
    }
}
