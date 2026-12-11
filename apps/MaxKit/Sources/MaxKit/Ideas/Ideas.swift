import Foundation

/// What accepting one idea creates, as `GET /v1/ideas` names it.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead
/// of failing the whole ideas list, so the row still shows its title.
public enum IdeaKind: OpenEnum {
    case chat
    case schedule
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "chat": self = .chat
        case "schedule": self = .schedule
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .chat: return "chat"
        case .schedule: return "schedule"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Why one idea, or the answer to accepting it, could not be read.
public enum IdeaMappingError: Error, Equatable {
    case unknownKind(String)
    case invalidDate(String)
}

extension IdeaMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unknownKind(let kind):
            return String(localized: "the ideas list returned an unknown kind: \(kind)", bundle: .module)
        case .invalidDate(let time):
            return String(localized: "the ideas list returned an invalid time: \(time)", bundle: .module)
        }
    }
}

/// One of Max's suggestions, as returned by `GET /v1/ideas`.
///
/// A schedule idea carries its `cron`; a chat idea's `cron` is nil. A kind
/// this app does not know decodes as `.unknown` instead of failing the
/// whole list.
public struct Idea: Identifiable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var why: String
    public var kind: IdeaKind
    public var prompt: String
    public var cron: String?
    public var createdAt: Date

    public init(
        id: String,
        title: String,
        why: String,
        kind: IdeaKind,
        prompt: String,
        cron: String?,
        createdAt: Date
    ) {
        self.id = id
        self.title = title
        self.why = why
        self.kind = kind
        self.prompt = prompt
        self.cron = cron
        self.createdAt = createdAt
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case why
        case kind
        case prompt
        case cron
        case createdAt = "created_at"
    }
}

extension Idea: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let kind = try container.decode(IdeaKind.self, forKey: .kind)
        let rawCreatedAt = try container.decode(String.self, forKey: .createdAt)
        let createdAt: Date
        do {
            createdAt = try isoDate(rawCreatedAt)
        } catch {
            throw IdeaMappingError.invalidDate(rawCreatedAt)
        }
        self.init(
            id: try container.decode(String.self, forKey: .id),
            title: try container.decode(String.self, forKey: .title),
            why: try container.decode(String.self, forKey: .why),
            kind: kind,
            prompt: try container.decode(String.self, forKey: .prompt),
            cron: try container.decodeIfPresent(String.self, forKey: .cron),
            createdAt: createdAt
        )
    }
}

/// What accepting an idea created: a chat that is already running, a
/// schedule saved disabled with `ask_risky` for the owner to review, or
/// something this build does not know yet, which opens nowhere.
public enum AcceptedIdea: Equatable, Sendable {
    case chat(conversationID: String, runID: String)
    case schedule(scheduleID: String)
    case unknown(String)
}

extension AcceptedIdea: Decodable {
    enum CodingKeys: String, CodingKey {
        case kind
        case conversationID = "conversation_id"
        case runID = "run_id"
        case scheduleID = "schedule_id"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawKind = try container.decode(String.self, forKey: .kind)
        switch rawKind {
        case IdeaKind.chat.rawValue:
            self = .chat(
                conversationID: try container.decode(String.self, forKey: .conversationID),
                runID: try container.decode(String.self, forKey: .runID)
            )
        case IdeaKind.schedule.rawValue:
            self = .schedule(
                scheduleID: try container.decode(String.self, forKey: .scheduleID)
            )
        default:
            self = .unknown(rawKind)
        }
    }
}

/// One idea row as the screens draw it: the glyph of what accepting it
/// creates, in its tint, the title and the why under it.
public struct IdeaRowModel: Identifiable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var subtitle: String
    public var icon: MaxIcon
    public var tint: MaxTheme.ColorToken

    public init(
        id: String, title: String, subtitle: String, icon: MaxIcon, tint: MaxTheme.ColorToken
    ) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.icon = icon
        self.tint = tint
    }
}

/// Maps one idea to its row. Pure. The glyph and tint follow Activity, so
/// one kind of work looks the same on every screen: a chat idea is the
/// `message-circle` in `textSecondary`, a schedule idea the `clock-3` in
/// `statusBlue`, and a kind this build does not know a neutral glyph.
public func ideaRowModel(_ idea: Idea) -> IdeaRowModel {
    switch idea.kind {
    case .chat:
        return IdeaRowModel(
            id: idea.id, title: idea.title, subtitle: idea.why, icon: .chat, tint: .textSecondary
        )
    case .schedule:
        return IdeaRowModel(
            id: idea.id, title: idea.title, subtitle: idea.why, icon: .clockThree,
            tint: .statusBlue
        )
    case .unknown:
        return IdeaRowModel(
            id: idea.id, title: idea.title, subtitle: idea.why, icon: .more,
            tint: .textSecondary
        )
    }
}
