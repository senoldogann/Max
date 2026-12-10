import Foundation

/// The conversation a cold connect opens: the owner's chat with the newest
/// activity, or nil when there is none.
///
/// A scheduled run's conversation is never the main chat, however new it is;
/// it still opens from Feed. Nil means the caller starts a new chat, which
/// covers both an empty list and a list of only scheduled conversations.
/// Newest is decided here from the activity times (last message, else
/// creation), not from the order maxd listed them in.
public func mainChatConversation(from conversations: [ConversationOut]) -> ConversationOut? {
    conversations
        .filter { $0.origin == .chat }
        .max(by: olderActivityFirst)
}

/// Whether the first conversation's activity is older than the second's.
/// Equal times fall back to the id, so the pick is the same on every load.
private func olderActivityFirst(_ lhs: ConversationOut, _ rhs: ConversationOut) -> Bool {
    let left = activityDate(lhs)
    let right = activityDate(rhs)
    if left != right { return left < right }
    return lhs.id < rhs.id
}

/// The last activity as a date; an unparseable time counts as oldest, so a
/// dated chat always wins over it.
private func activityDate(_ conversation: ConversationOut) -> Date {
    (try? isoDate(conversation.lastMessageAt ?? conversation.createdAt)) ?? .distantPast
}
