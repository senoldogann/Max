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
    /// Whether the owner pinned this chat: pinned chats list first.
    public var pinned: Bool

    public init(id: String, title: String, preview: String?, activityAt: Date?, pinned: Bool) {
        self.id = id
        self.title = title
        self.preview = preview
        self.activityAt = activityAt
        self.pinned = pinned
    }
}

/// How long the drawer's search waits after a keystroke before it filters.
public enum SideChatSearch {
    public static let debounceMilliseconds = 250
}

/// The rows for the drawer's list, pinned chats first and then newest activity
/// first, without the open conversation and without the idea-generation runs.
///
/// The search happens in the engine, which matches the title and the message text. Its
/// answer is shown as it arrives, minus the open chat, because a local match on the
/// title and preview would drop rows the engine found in an older message. The engine
/// starts the idea runs itself and Ideas already shows what they made, so they are
/// noise in a list of the owner's chats; Activity still opens them.
public func sideChatRows(
    from conversations: [ConversationOut], excluding openID: String?, locale: Locale
) -> [DrawerSideChat] {
    conversations
        .filter { $0.id != openID && $0.titleKind != .ideas }
        .map { drawerSideChat(from: $0, locale: locale) }
        .sorted(by: pinnedFirstThenNewest)
}

/// The row for one conversation: the display title, else the stored title, else the
/// localized fallback for the conversation's origin; the preview as one line; and
/// its last activity.
public func drawerSideChat(from conversation: ConversationOut, locale: Locale) -> DrawerSideChat {
    let literal = [conversation.displayTitle, conversation.title]
        .compactMap { $0.flatMap(oneLineText) }.first
    let title = engineConversationTitle(kind: conversation.titleKind, locale: locale)
        ?? literal ?? fallbackTitle(for: conversation.origin, locale: locale)
    let kind = conversation.previewKind
    // An unknown kind has no words of its own, so the stored preview
    // reads instead of an empty line.
    let kindText = (kind?.text(locale: locale)).flatMap { $0.isEmpty ? nil : $0 }
    let preview = (kindText ?? conversation.preview).flatMap(oneLineText)
    return DrawerSideChat(
        id: conversation.id,
        title: title,
        preview: kind?.repeatsTitle == true ? nil : preview,
        activityAt: conversationDate(conversation.lastMessageAt ?? conversation.createdAt),
        pinned: conversation.pinned
    )
}

/// The title for a conversation with neither a display title nor a stored
/// one: a scheduled run reads as scheduled work, a chat as a new chat, and
/// an origin this build does not know as a new chat.
private func fallbackTitle(for origin: ConversationOrigin, locale: Locale) -> String {
    switch origin {
    case .scheduled:
        return String(localized: LocalizedStringResource("Scheduled work", locale: locale, bundle: .module))
    case .chat, .unknown:
        return String(localized: LocalizedStringResource("New chat", locale: locale, bundle: .module))
    }
}

/// The search text to send: trimmed, and nil when nothing is left.
public func sideChatSearchQuery(_ raw: String) -> String? {
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.isEmpty ? nil : trimmed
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

/// The pin toggle's words: pinning an unpinned chat, or unpinning a pinned one.
public func pinToggleTitle(pinned: Bool, locale: Locale) -> String {
    let key = pinned ? "Unpin chat" : "Pin chat"
    return String(localized: LocalizedStringResource(
        String.LocalizationValue(key), locale: locale, bundle: .module))
}

/// Pinned chats first (the engine orders the same way), then newest activity
/// first within each group.
private func pinnedFirstThenNewest(_ lhs: DrawerSideChat, _ rhs: DrawerSideChat) -> Bool {
    if lhs.pinned != rhs.pinned { return lhs.pinned }
    return newestActivityFirst(lhs, rhs)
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
