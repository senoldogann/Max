import Foundation

/// The Spotlight domain Max's chats are indexed under. Deleting the domain
/// removes every chat Max ever indexed, which is what unpairing wants.
public let spotlightChatDomainIdentifier = "dev.senoldogan.max.chats"

/// The identifier one chat is indexed under.
///
/// The prefix keeps a chat's identifier apart from anything else Max may
/// index later, and `spotlightConversationID(fromIdentifier:)` reads it
/// back, so a tapped result opens the chat it came from.
public func spotlightChatIdentifier(for conversationID: String) -> String {
    "chat." + conversationID
}

/// The conversation id inside a Spotlight identifier, or nil when the
/// identifier is not one of Max's chats.
public func spotlightConversationID(fromIdentifier identifier: String) -> String? {
    let prefix = "chat."
    guard identifier.hasPrefix(prefix) else { return nil }
    let id = String(identifier.dropFirst(prefix.count))
    return id.isEmpty ? nil : id
}

/// One chat as Spotlight holds it: what a result shows and how it is found.
///
/// A blank title is not a result the owner can tell apart, so it reads the
/// same "New chat" the drawer shows. The excerpt is one line, capped, and
/// absent when there is nothing to say.
public struct SpotlightChat: Equatable, Sendable {
    /// The title a chat without one shows, the same words the drawer uses.
    public static let untitled = "New chat"
    /// The longest excerpt a result carries.
    public static let excerptLimit = 180

    public let conversationID: String
    public let title: String
    public let excerpt: String?
    /// The last activity, which Spotlight sorts and shows as the date.
    public let updatedAt: Date
    /// Extra words a search may match, in the order they were given.
    public let keywords: [String]

    public init?(
        conversationID: String,
        title: String?,
        excerpt: String?,
        updatedAt: Date,
        keywords: [String] = []
    ) {
        let id = conversationID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !id.isEmpty else { return nil }
        self.conversationID = id
        let trimmedTitle = title?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        self.title = trimmedTitle.isEmpty ? Self.untitled : trimmedTitle
        self.excerpt = spotlightText(excerpt)
        self.updatedAt = updatedAt
        self.keywords = spotlightKeywords(keywords)
    }

    /// The identifier this chat is indexed under.
    public var identifier: String {
        spotlightChatIdentifier(for: conversationID)
    }
}

/// One line of result text, trimmed and capped, or nil when nothing is left.
func spotlightText(_ text: String?) -> String? {
    guard let line = oneLineText(text ?? "") else { return nil }
    let trimmed = String(line.prefix(SpotlightChat.excerptLimit))
        .trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.isEmpty ? nil : trimmed
}

/// Keywords without blanks and without repeats: the first spelling of a
/// word wins and the order the caller gave is kept, so the same chat always
/// indexes the same way.
func spotlightKeywords(_ keywords: [String]) -> [String] {
    var seen = Set<String>()
    var result: [String] = []
    for keyword in keywords {
        let trimmed = keyword.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { continue }
        guard seen.insert(trimmed.lowercased()).inserted else { continue }
        result.append(trimmed)
    }
    return result
}

/// What one result shows, as plain values.
///
/// The CoreSpotlight attribute set is built from this in
/// `CoreSpotlightChatIndex.swift`, so the values a result carries are
/// decided here, where a test can check them without the framework.
public struct SpotlightChatAttributes: Equatable, Sendable {
    public let title: String
    public let contentDescription: String
    public let keywords: [String]
    /// The last activity, which Spotlight shows as the result's date.
    public let contentModificationDate: Date

    public init(title: String, contentDescription: String, keywords: [String], contentModificationDate: Date) {
        self.title = title
        self.contentDescription = contentDescription
        self.keywords = keywords
        self.contentModificationDate = contentModificationDate
    }
}

/// The values a chat's result carries: its title, its excerpt (or the title
/// again when there is none, so a result never reads an empty line), its
/// keywords and its date.
public func spotlightAttributes(for chat: SpotlightChat) -> SpotlightChatAttributes {
    SpotlightChatAttributes(
        title: chat.title,
        contentDescription: chat.excerpt ?? chat.title,
        keywords: chat.keywords,
        contentModificationDate: chat.updatedAt
    )
}

/// The chat a drawer row stands for, or nil when the row has no usable id.
///
/// The drawer's rows are what the Mac has loaded, so they are what Spotlight
/// gets; a row without a date is indexed as just seen rather than skipped,
/// because its text is still worth finding.
public func spotlightChat(from row: DrawerSideChat, now: Date) -> SpotlightChat? {
    SpotlightChat(
        conversationID: row.id,
        title: row.title,
        excerpt: row.preview,
        updatedAt: row.activityAt ?? now,
        keywords: []
    )
}
