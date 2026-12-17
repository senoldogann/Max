import Foundation

/// What one library item is, as `GET /v1/library` names it: a media file
/// (a picture, and videos when they exist) or any other file. Mirrors the
/// engine's `LibraryKind`.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the whole list.
public enum LibraryKind: OpenEnum {
    case file
    case media
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "file": self = .file
        case "media": self = .media
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .file: return "file"
        case .media: return "media"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Who produced one library item, as `GET /v1/library` names it: the owner
/// sent it, Max made it, or a browser download kept it. Mirrors the
/// engine's `LibrarySource`.
///
/// An unknown source from a newer engine decodes as `.unknown` instead of
/// failing the whole list.
public enum LibrarySource: OpenEnum {
    case you
    case max
    case web
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "you": self = .you
        case "max": self = .max
        case "web": self = .web
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown source round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .you: return "you"
        case .max: return "max"
        case .web: return "web"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a source this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Why one library item could not be read.
public enum LibraryMappingError: Error, Equatable {
    case invalidDate(String)
}

extension LibraryMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .invalidDate(let time):
            return String(
                localized: "the library returned an invalid time: \(time)", bundle: .module
            )
        }
    }
}

/// One item of the library listing, as `GET /v1/library` sends it: what it
/// is, where it came from and when it landed.
///
/// The wire names are snake case. A kind or source this build does not know
/// decodes as `.unknown` instead of failing the whole list. `conversationID`
/// names the chat the file belongs to; nil when a later source has none.
/// `messageID` names the message that carried it (task 914); nil until a
/// message claims it, and absent from an older engine's listing.
public struct LibraryEntry: Identifiable, Equatable, Sendable {
    public var id: String
    public var kind: LibraryKind
    public var source: LibrarySource
    public var name: String
    public var contentType: String
    public var size: Int
    public var createdAt: Date
    public var conversationID: String?
    public var messageID: String?
    /// Optional metadata (task 871), absent from an older engine.
    public var chatTitle: String?
    public var width: Int?
    public var height: Int?
    public var durationSeconds: Double?

    public init(
        id: String,
        kind: LibraryKind,
        source: LibrarySource,
        name: String,
        contentType: String,
        size: Int,
        createdAt: Date,
        conversationID: String?,
        messageID: String? = nil,
        chatTitle: String? = nil,
        width: Int? = nil,
        height: Int? = nil,
        durationSeconds: Double? = nil
    ) {
        self.id = id
        self.kind = kind
        self.source = source
        self.name = name
        self.contentType = contentType
        self.size = size
        self.createdAt = createdAt
        self.conversationID = conversationID
        self.messageID = messageID
        self.chatTitle = chatTitle
        self.width = width
        self.height = height
        self.durationSeconds = durationSeconds
    }

    enum CodingKeys: String, CodingKey {
        case id
        case kind
        case source
        case name
        case contentType = "content_type"
        case size
        case createdAt = "created_at"
        case conversationID = "conversation_id"
        case messageID = "message_id"
        case chatTitle = "chat_title"
        case width
        case height
        case durationSeconds = "duration_seconds"
    }
}

extension LibraryEntry: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawCreatedAt = try container.decode(String.self, forKey: .createdAt)
        let createdAt: Date
        do {
            createdAt = try isoDate(rawCreatedAt)
        } catch {
            throw LibraryMappingError.invalidDate(rawCreatedAt)
        }
        self.init(
            id: try container.decode(String.self, forKey: .id),
            kind: try container.decode(LibraryKind.self, forKey: .kind),
            source: try container.decode(LibrarySource.self, forKey: .source),
            name: try container.decode(String.self, forKey: .name),
            contentType: try container.decode(String.self, forKey: .contentType),
            size: try container.decode(Int.self, forKey: .size),
            createdAt: createdAt,
            conversationID: try container.decodeIfPresent(String.self, forKey: .conversationID),
            messageID: try container.decodeIfPresent(String.self, forKey: .messageID),
            chatTitle: try container.decodeIfPresent(String.self, forKey: .chatTitle),
            width: try container.decodeIfPresent(Int.self, forKey: .width),
            height: try container.decodeIfPresent(Int.self, forKey: .height),
            durationSeconds: try container.decodeIfPresent(Double.self, forKey: .durationSeconds)
        )
    }
}

/// One day of the library, as the screen groups it: the day's start and the
/// day's items, newest first within the day.
public struct LibraryDaySection: Identifiable, Equatable, Sendable {
    /// The day's start in the caller's calendar, the section's identity.
    public var day: Date
    public var items: [LibraryEntry]

    public var id: Date { day }

    public init(day: Date, items: [LibraryEntry]) {
        self.day = day
        self.items = items
    }
}

/// Groups items into day sections, newest day first and newest first within
/// each day. The caller passes the calendar, so the owner's time zone decides
/// which day an item belongs to.
public func libraryDaySections(
    _ items: [LibraryEntry], calendar: Calendar
) -> [LibraryDaySection] {
    Dictionary(grouping: items, by: { calendar.startOfDay(for: $0.createdAt) })
        .map { day, rows in
            LibraryDaySection(day: day, items: rows.sorted { $0.createdAt > $1.createdAt })
        }
        .sorted { $0.day > $1.day }
}

/// Splits items into the Files and Media tabs' rows, each in the order
/// given. A kind this build does not know yet lands in Files: it is not
/// known to be media, so the media tab must not claim it.
public func splitLibraryItems(
    _ items: [LibraryEntry]
) -> (files: [LibraryEntry], media: [LibraryEntry]) {
    var files: [LibraryEntry] = []
    var media: [LibraryEntry] = []
    for item in items {
        if item.kind == .media {
            media.append(item)
        } else {
            files.append(item)
        }
    }
    return (files, media)
}

/// Where a library item's "Go to chat" lands (task 914): the chat it
/// came from, and the message that carried it when the listing names
/// one. Nil target, no button; nil message, the chat opens at its end.
public struct LibraryChatTarget: Equatable, Sendable {
    public var conversationID: String
    public var messageID: String?

    public init(conversationID: String, messageID: String?) {
        self.conversationID = conversationID
        self.messageID = messageID
    }
}

extension LibraryEntry {
    /// The chat this item opens, or nil when it belongs to none.
    public var chatTarget: LibraryChatTarget? {
        conversationID.map { LibraryChatTarget(conversationID: $0, messageID: messageID) }
    }
}
