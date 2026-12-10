import Foundation

/// One row in the drawer's "SIDE CHATS" list: a conversation the owner can switch to.
public struct DrawerSideChat: Identifiable, Equatable, Sendable {
    public var id: String
    /// The title to show. Never empty: a conversation without one reads "New chat".
    public var title: String
    /// The last message as one line, or nil when there is none to show.
    public var preview: String?
    /// The last activity, for newest-first ordering. Nil when no date parses.
    public var activityAt: Date?

    public init(id: String, title: String, preview: String?, activityAt: Date?) {
        self.id = id
        self.title = title
        self.preview = preview
        self.activityAt = activityAt
    }
}

/// How long the drawer's search waits after a keystroke before it filters.
public enum SideChatSearch {
    public static let debounceMilliseconds = 250
}

/// The rows for the drawer's list, newest activity first, without the open conversation.
///
/// `query` filters on the row's own text, its title and its preview; a blank query
/// lists every conversation. The engine also matches the same query against the
/// message text, so its answer can hold rows this filter drops before that lands.
public func sideChatRows(
    from conversations: [ConversationOut], excluding openID: String?, query: String
) -> [DrawerSideChat] {
    let needle = sideChatSearchKey(query).trimmingCharacters(in: .whitespaces)
    return conversations
        .filter { $0.id != openID }
        .map(drawerSideChat(from:))
        .filter { row in
            guard !needle.isEmpty else { return true }
            return sideChatSearchKey(row.title).contains(needle)
                || sideChatSearchKey(row.preview ?? "").contains(needle)
        }
        .sorted(by: newestActivityFirst)
}

/// The row for one conversation: the display title, else the stored title, else "New chat";
/// the preview as one line; and its last activity.
public func drawerSideChat(from conversation: ConversationOut) -> DrawerSideChat {
    let title = [conversation.displayTitle, conversation.title]
        .compactMap { $0.flatMap(oneLineText) }
        .first ?? "New chat"
    return DrawerSideChat(
        id: conversation.id,
        title: title,
        preview: conversation.preview.flatMap(oneLineText),
        activityAt: conversationDate(conversation.lastMessageAt ?? conversation.createdAt)
    )
}

/// The search text to send: trimmed, and nil when nothing is left.
public func sideChatSearchQuery(_ raw: String) -> String? {
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.isEmpty ? nil : trimmed
}

/// The comparable form of a search text: lowercase, Turkish `I`, `İ` and `ı` all read
/// as `i`, and accents drop. "İSTANBUL", "İstanbul" and "istanbul" all match, and so
/// do "fıstık" and "fistik".
public func sideChatSearchKey(_ text: String) -> String {
    text
        .replacingOccurrences(of: "İ", with: "i")
        .replacingOccurrences(of: "I", with: "i")
        .replacingOccurrences(of: "ı", with: "i")
        .lowercased()
        .folding(
            options: [.diacriticInsensitive, .widthInsensitive],
            locale: Locale(identifier: "en_US_POSIX")
        )
}

/// One line of text: line breaks and tabs become spaces, runs of spaces collapse,
/// and an empty result is nil.
public func oneLineText(_ text: String) -> String? {
    let joined = text
        .replacingOccurrences(of: "\r\n", with: " ")
        .replacingOccurrences(of: "\n", with: " ")
        .replacingOccurrences(of: "\r", with: " ")
        .replacingOccurrences(of: "\t", with: " ")
    let collapsed = joined.split(separator: " ", omittingEmptySubsequences: true)
        .joined(separator: " ")
    return collapsed.isEmpty ? nil : collapsed
}

/// The conversation's date, or nil when the engine's text does not parse.
private func conversationDate(_ text: String) -> Date? {
    try? isoDate(text)
}

/// Newest activity first. Rows without a date come last, and equal dates fall back
/// to the id, so the order is the same on every load.
private func newestActivityFirst(_ lhs: DrawerSideChat, _ rhs: DrawerSideChat) -> Bool {
    switch (lhs.activityAt, rhs.activityAt) {
    case (let left?, let right?):
        if left != right { return left > right }
    case (nil, _?):
        return false
    case (_?, nil):
        return true
    case (nil, nil):
        break
    }
    return lhs.id < rhs.id
}
