import Foundation

/// What kind of work an idea suggests, as `GET /v1/ideas` names it: a
/// chat, a recurring schedule, or one of the jobs the list draws its own
/// glyph for. maxd sends `chat` and `schedule` today; the rest are read
/// so a newer engine's idea still shows its title and a fitting glyph
/// instead of the neutral one.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead
/// of failing the whole ideas list, so the row still shows its title.
public enum IdeaKind: OpenEnum {
    case chat
    case schedule
    /// A recurring check that follows something over time.
    case tracking
    /// A trip or a journey to plan.
    case travel
    /// Something to read, practise or learn.
    case learning
    /// A document to write or check.
    case documents
    /// Progress toward a goal.
    case goals
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "chat": self = .chat
        case "schedule": self = .schedule
        case "tracking": self = .tracking
        case "travel": self = .travel
        case "learning": self = .learning
        case "documents": self = .documents
        case "goals": self = .goals
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .chat: return "chat"
        case .schedule: return "schedule"
        case .tracking: return "tracking"
        case .travel: return "travel"
        case .learning: return "learning"
        case .documents: return "documents"
        case .goals: return "goals"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Why one idea could not be read.
public enum IdeaMappingError: Error, Equatable {
    case invalidDate(String)
}

extension IdeaMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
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

/// One idea row as the screens draw it: the glyph of the kind of work it
/// suggests, in its tint, the title and the why under it.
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
/// one kind of work looks the same on every screen, and every kind the app
/// knows draws its own glyph (task 596): a chat idea is the `message-circle`
/// in `textSecondary`, a schedule idea the `clock-3` in `statusBlue`, and a
/// kind this build does not know the neutral `ellipsis`.
public func ideaRowModel(_ idea: Idea) -> IdeaRowModel {
    IdeaRowModel(
        id: idea.id, title: idea.title, subtitle: idea.why,
        icon: ideaIcon(idea.kind), tint: ideaTint(idea.kind)
    )
}

/// The glyph of one idea kind, from the app's own mono Lucide set: one glyph
/// per kind, so an idea reads at a glance without its words. A kind this
/// build does not know keeps the neutral `ellipsis` it had.
public func ideaIcon(_ kind: IdeaKind) -> MaxIcon {
    switch kind {
    case .chat: return .chat
    case .schedule: return .clockThree
    case .tracking: return .bell
    case .travel: return .globe
    case .learning: return .lightbulb
    case .documents: return .fileText
    case .goals: return .squareCheck
    case .unknown: return .more
    }
}

/// The tile tint beside the glyph: the schedule's `statusBlue`, as before,
/// and the quiet `textSecondary` for every other kind.
public func ideaTint(_ kind: IdeaKind) -> MaxTheme.ColorToken {
    switch kind {
    case .schedule: return .statusBlue
    default: return .textSecondary
    }
}
