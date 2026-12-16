import Foundation

/// Who made one MEMORY.md change, as `GET /v1/memory-changes` names it:
/// a chat edit, a reflection or review pass, or the owner's own save.
/// Mirrors the engine's history actors.
///
/// An unknown actor from a newer engine decodes as `.unknown` instead of
/// failing the whole list.
public enum MemoryChangeActor: OpenEnum {
    case chat
    case reflection
    case review
    case owner
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "chat": self = .chat
        case "reflection": self = .reflection
        case "review": self = .review
        case "owner": self = .owner
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown actor round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .chat: return "chat"
        case .reflection: return "reflection"
        case .review: return "review"
        case .owner: return "owner"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent an actor this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// What one MEMORY.md change did, as `GET /v1/memory-changes` names it:
/// an entry op, the owner's editor save, or a tidy rewrite. Mirrors the
/// engine's history ops.
///
/// An unknown op from a newer engine decodes as `.unknown` instead of
/// failing the whole list.
public enum MemoryChangeOp: OpenEnum {
    case add
    case update
    case move
    case remove
    case merge
    case ownerSave
    case tidy
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "add": self = .add
        case "update": self = .update
        case "move": self = .move
        case "remove": self = .remove
        case "merge": self = .merge
        case "owner_save": self = .ownerSave
        case "tidy": self = .tidy
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown op round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .add: return "add"
        case .update: return "update"
        case .move: return "move"
        case .remove: return "remove"
        case .merge: return "merge"
        case .ownerSave: return "owner_save"
        case .tidy: return "tidy"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent an op this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One committed MEMORY.md change, as `GET /v1/memory-changes` sends it.
///
/// The wire names are snake case. Actor and op decode tolerantly: a value
/// this build does not know becomes `.unknown` instead of failing the
/// page. A forgotten entry's row carries no text (`beforeText` and
/// `afterText` nil with reason `forget`); an owner save and a tidy
/// rewrite are text-less rows too.
public struct MemoryChange: Identifiable, Equatable, Sendable {
    public var id: Int
    public var actor: MemoryChangeActor
    public var op: MemoryChangeOp
    public var section: String?
    public var sectionBefore: String?
    public var beforeText: String?
    public var afterText: String?
    public var source: String?
    public var reason: String?
    public var createdAt: Date

    public init(
        id: Int,
        actor: MemoryChangeActor,
        op: MemoryChangeOp,
        section: String?,
        sectionBefore: String?,
        beforeText: String?,
        afterText: String?,
        source: String?,
        reason: String?,
        createdAt: Date
    ) {
        self.id = id
        self.actor = actor
        self.op = op
        self.section = section
        self.sectionBefore = sectionBefore
        self.beforeText = beforeText
        self.afterText = afterText
        self.source = source
        self.reason = reason
        self.createdAt = createdAt
    }

    /// Whether this row is a forget: the entry and its text are gone, so
    /// the list names the row instead of showing text.
    public var isForget: Bool {
        op == .remove && reason == "forget"
    }

    enum CodingKeys: String, CodingKey {
        case id
        case actor
        case op
        case section
        case sectionBefore = "section_before"
        case beforeText = "before_text"
        case afterText = "after_text"
        case source
        case reason
        case createdAt = "created_at"
    }
}

extension MemoryChange: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: try container.decode(Int.self, forKey: .id),
            actor: try container.decode(MemoryChangeActor.self, forKey: .actor),
            op: try container.decode(MemoryChangeOp.self, forKey: .op),
            section: try container.decodeIfPresent(String.self, forKey: .section),
            sectionBefore: try container.decodeIfPresent(String.self, forKey: .sectionBefore),
            beforeText: try container.decodeIfPresent(String.self, forKey: .beforeText),
            afterText: try container.decodeIfPresent(String.self, forKey: .afterText),
            source: try container.decodeIfPresent(String.self, forKey: .source),
            reason: try container.decodeIfPresent(String.self, forKey: .reason),
            createdAt: try isoDate(container.decode(String.self, forKey: .createdAt))
        )
    }
}

/// One page of recent MEMORY.md changes, newest first. `nextBefore` is
/// the cursor for the next page, nil at the end of the history.
public struct MemoryChangesPage: Equatable, Sendable {
    public var changes: [MemoryChange]
    public var nextBefore: Int?

    public init(changes: [MemoryChange], nextBefore: Int?) {
        self.changes = changes
        self.nextBefore = nextBefore
    }

    enum CodingKeys: String, CodingKey {
        case changes
        case nextBefore = "next_before"
    }
}

extension MemoryChangesPage: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            changes: try container.decode([MemoryChange].self, forKey: .changes),
            nextBefore: try container.decodeIfPresent(Int.self, forKey: .nextBefore)
        )
    }
}
