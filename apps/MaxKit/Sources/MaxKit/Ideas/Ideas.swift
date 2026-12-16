import Foundation

/// What kind of work an idea suggests, as `GET /v1/ideas` names it: a
/// chat or a recurring schedule, exactly the values of `IdeaOut.kind` in
/// `engine/openapi.json`. A new kind lands in the engine contract first,
/// then here with its glyph in `ideaIcon`.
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

/// Why one idea could not be read.
public enum IdeaMappingError: Error, Equatable {
    case invalidDate(String)
}

extension IdeaMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .invalidDate(let time):
            return String(localized: "the ideas list returned an invalid time: \(time)", table: "Ideas", bundle: .module)
        }
    }
}

/// One of Max's suggestions, as returned by `GET /v1/ideas`.
///
/// A schedule idea carries its `cron`; a chat idea's `cron` is nil. A kind
/// this app does not know decodes as `.unknown` instead of failing the
/// whole list. The engine may include one emoji to illustrate this idea.
public struct Idea: Identifiable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var why: String
    public var kind: IdeaKind
    public var prompt: String
    public var cron: String?
    public var createdAt: Date
    public var emoji: String?

    public init(
        id: String,
        title: String,
        why: String,
        kind: IdeaKind,
        prompt: String,
        cron: String?,
        createdAt: Date,
        emoji: String? = nil
    ) {
        self.id = id
        self.title = title
        self.why = why
        self.kind = kind
        self.prompt = prompt
        self.cron = cron
        self.createdAt = createdAt
        self.emoji = emoji
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case why
        case kind
        case prompt
        case cron
        case createdAt = "created_at"
        case emoji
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
            createdAt: createdAt,
            emoji: try container.decodeIfPresent(String.self, forKey: .emoji)
        )
    }
}

/// One idea row as the screens draw it: an optional emoji, a fallback
/// Lucide icon, its status dot if any, the title and the why.
public struct IdeaRowModel: Identifiable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var subtitle: String
    public var icon: MaxIcon
    public var ink: MaxTheme.ColorToken
    public var statusDot: MaxTheme.ColorToken?
    public var emoji: String?

    public var glyphContainerIdentifier: String {
        emoji == nil ? "idea-row-icon" : "idea-row-emoji"
    }

    public init(
        id: String, title: String, subtitle: String, icon: MaxIcon,
        ink: MaxTheme.ColorToken, statusDot: MaxTheme.ColorToken?, emoji: String? = nil
    ) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.icon = icon
        self.ink = ink
        self.statusDot = statusDot
        self.emoji = emoji
    }
}

/// Maps one idea to its row. Pure. Its emoji takes the place of the Lucide
/// glyph when present. The fallback glyph and dot follow Activity, so
/// one kind of work looks the same on every screen, and every kind the app
/// knows draws its own glyph (task 596): a chat idea is the `message-circle`
/// in `textSecondary` with no dot, a schedule idea the `clock-3` in
/// `textPrimary` with a `statusBlue` dot, and a kind this build does not
/// know the neutral `ellipsis`.
public func ideaRowModel(_ idea: Idea) -> IdeaRowModel {
    let icon = ideaIcon(idea.kind)
    switch idea.kind {
    case .chat:
        return IdeaRowModel(
            id: idea.id, title: idea.title, subtitle: idea.why, icon: icon,
            ink: .textSecondary, statusDot: nil, emoji: idea.emoji
        )
    case .schedule:
        return IdeaRowModel(
            id: idea.id, title: idea.title, subtitle: idea.why, icon: icon,
            ink: .textPrimary, statusDot: .statusBlue, emoji: idea.emoji
        )
    case .unknown:
        return IdeaRowModel(
            id: idea.id, title: idea.title, subtitle: idea.why, icon: icon,
            ink: .textSecondary, statusDot: nil, emoji: idea.emoji
        )
    }
}

/// The glyph of one idea kind, from the app's own mono Lucide set: one glyph
/// per kind, so an idea reads at a glance without its words. A kind this
/// build does not know keeps the neutral `ellipsis` it had.
public func ideaIcon(_ kind: IdeaKind) -> MaxIcon {
    switch kind {
    case .chat: return .chat
    case .schedule: return .clockThree
    case .unknown: return .more
    }
}
