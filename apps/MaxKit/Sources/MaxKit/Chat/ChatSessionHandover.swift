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
        preparedHandover = handover
        startsOnNewConversation = handover.isOnNewConversation
        draftRecoveredIDs.formUnion(handover.draftRecoveredIDs)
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
    ///   itself, without the entries the old draft already holds: both
    ///   sessions may have seen the same 404 for them.
    /// - The notice the old session had not shown, unless the start set
    ///   its own.
    public func finish(replacing handover: ChatSessionHandover) {
        conversationsDeletedHere.formUnion(handover.conversationsDeletedHere)
        if handover.isOnNewConversation, preparedHandover?.isOnNewConversation != true,
            (selectingConversationID ?? conversationID) != nil {
            startNewConversation()
        }
        let startedWith = draftRemoving(textsAlsoHeld(by: handover), from: draft)
        if !handover.draft.isEmpty || startedWith != draft {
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

    /// The texts this session recovered itself, oldest first, whose
    /// entries the replaced session's draft holds as well.
    private func textsAlsoHeld(by handover: ChatSessionHandover) -> [String] {
        let handedAtPrepare = preparedHandover?.draftRecoveredIDs ?? []
        let ownAndHeld = draftRecoveredIDs.subtracting(handedAtPrepare).intersection(handover.draftRecoveredIDs)
        return posts.filter { ownAndHeld.contains($0.id) }.sorted { $0.date < $1.date }.map(\.text)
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
