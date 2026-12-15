import Foundation

/// A goal's lifecycle state, mirroring the engine's `GoalStatus`.
///
/// An unknown status from a newer engine decodes as `.unknown` instead
/// of failing the whole goals list, so the goal still shows.
public enum GoalStatus: OpenEnum {
    case tracking
    case active
    case done
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "tracking": self = .tracking
        case "active": self = .active
        case "done": self = .done
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown status round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .tracking: return "tracking"
        case .active: return "active"
        case .done: return "done"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a status this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One goal, as returned by the goal routes.
///
/// Mirrors the engine's `GoalOut` exactly. Dates stay ISO 8601 strings, like
/// the other models in `Models.swift`.
public struct Goal: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String
    public var category: String
    public var status: GoalStatus
    public var progressNote: String
    public var createdAt: String
    public var parentID: String?
    public var previousStatus: GoalStatus?

    public init(
        id: String, title: String, category: String, status: GoalStatus,
        progressNote: String, createdAt: String, parentID: String? = nil,
        previousStatus: GoalStatus? = nil
    ) {
        self.id = id
        self.title = title
        self.category = category
        self.status = status
        self.progressNote = progressNote
        self.createdAt = createdAt
        self.parentID = parentID
        self.previousStatus = previousStatus
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case category
        case status
        case progressNote = "progress_note"
        case createdAt = "created_at"
        case parentID = "parent_id"
        case previousStatus = "previous_status"
    }
}

/// The body for creating a goal. Mirrors the engine's `GoalSpec`.
public struct GoalSpec: Codable, Equatable, Sendable {
    public var title: String
    public var category: String
    public var status: GoalStatus
    public var progressNote: String
    public var parentID: String?

    public init(
        title: String, category: String, status: GoalStatus, progressNote: String,
        parentID: String? = nil
    ) {
        self.title = title
        self.category = category
        self.status = status
        self.progressNote = progressNote
        self.parentID = parentID
    }

    enum CodingKeys: String, CodingKey {
        case title
        case category
        case status
        case progressNote = "progress_note"
        case parentID = "parent_id"
    }
}

/// The body for updating a goal. Mirrors the engine's `GoalPatch`.
///
/// Only the fields that are set are sent: the engine merges the patch over the
/// stored goal. The explicit null parent detaches a subgoal.
public struct GoalPatch: Codable, Equatable, Sendable {
    public var title: String?
    public var category: String?
    public var status: GoalStatus?
    public var progressNote: String?
    public var detachFromParent: Bool

    public init(
        title: String?, category: String?, status: GoalStatus?, progressNote: String?,
        detachFromParent: Bool = false
    ) {
        self.title = title
        self.category = category
        self.status = status
        self.progressNote = progressNote
        self.detachFromParent = detachFromParent
    }

    enum CodingKeys: String, CodingKey {
        case title
        case category
        case status
        case progressNote = "progress_note"
        case parentID = "parent_id"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        title = try container.decodeIfPresent(String.self, forKey: .title)
        category = try container.decodeIfPresent(String.self, forKey: .category)
        status = try container.decodeIfPresent(GoalStatus.self, forKey: .status)
        progressNote = try container.decodeIfPresent(String.self, forKey: .progressNote)
        detachFromParent = try container.contains(.parentID) && container.decodeNil(forKey: .parentID)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(title, forKey: .title)
        try container.encodeIfPresent(category, forKey: .category)
        try container.encodeIfPresent(status, forKey: .status)
        try container.encodeIfPresent(progressNote, forKey: .progressNote)
        if detachFromParent { try container.encodeNil(forKey: .parentID) }
    }
}

/// Whether a schedule repeats or runs once, mirroring the engine's `ScheduleKind`.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the whole schedules list, so the row still shows.
public enum ScheduleKind: OpenEnum {
    case cron
    case once
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "cron": self = .cron
        case "once": self = .once
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .cron: return "cron"
        case .once: return "once"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// How much a schedule may do without asking, mirroring the engine's `ApprovalMode`.
///
/// An unknown mode from a newer engine decodes as `.unknown` instead of
/// failing the whole schedules list, so the row still shows.
public enum ApprovalMode: OpenEnum {
    case fullAuto
    case askRisky
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "full_auto": self = .fullAuto
        case "ask_risky": self = .askRisky
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown mode round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .fullAuto: return "full_auto"
        case .askRisky: return "ask_risky"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a mode this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Which provider runs a schedule, mirroring the engine's `ProviderName`.
///
/// An unknown provider from a newer engine decodes as `.unknown` instead
/// of failing the whole schedules list, so the row still names it.
public enum ProviderName: OpenEnum {
    case claudeSubscription
    case claudeAPI
    case opencodeGo
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "claude-subscription": self = .claudeSubscription
        case "claude-api": self = .claudeAPI
        case "opencode-go": self = .opencodeGo
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown provider round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .claudeSubscription: return "claude-subscription"
        case .claudeAPI: return "claude-api"
        case .opencodeGo: return "opencode-go"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a provider this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Why a schedule cannot run, mirroring the engine's `ScheduleBlocked`.
///
/// The kind stays a plain string: an unknown kind from a newer engine
/// decodes and shows no line, instead of failing the whole list.
public struct ScheduleBlocked: Codable, Equatable, Sendable {
    public var kind: String
    public var provider: String
    public var configuredProvider: String

    public init(kind: String, provider: String, configuredProvider: String) {
        self.kind = kind
        self.provider = provider
        self.configuredProvider = configuredProvider
    }

    enum CodingKeys: String, CodingKey {
        case kind
        case provider
        case configuredProvider = "configured_provider"
    }
}

/// One schedule, as returned by the schedule routes.
///
/// Mirrors the engine's `ScheduleOut` exactly. Dates stay ISO 8601 strings, like
/// the other models in `Models.swift`; `runAt` is always UTC on the wire.
public struct Schedule: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var goalID: String?
    public var prompt: String
    public var kind: ScheduleKind
    public var cron: String?
    public var runAt: String?
    public var timezone: String
    public var needsDesktop: Bool
    public var approvalMode: ApprovalMode
    public var provider: ProviderName
    public var enabled: Bool
    public var lastSlot: String?
    public var createdAt: String
    /// Why this schedule cannot run on the engine's configured provider.
    /// Optional so older engines still decode.
    public var blocked: ScheduleBlocked?
    /// Runs in a row that did not finish since the last one that did.
    /// Optional so older engines still decode.
    public var consecutiveFailures: Int?
    /// The schedule's home chat, where every run appends (task 567).
    /// Absent from an older engine and when the home was deleted, so
    /// the editor offers no chat to open then.
    public var conversationID: String?
    /// `agent` when Max created it from a chat (task 326), `owner` otherwise.
    /// Read openly and optional, so an older engine or a newer value decodes.
    public var createdBy: String?

    /// Whether Max created this schedule itself; its row says so.
    public var createdByMax: Bool { createdBy == "agent" }

    public init(
        id: String, goalID: String?, prompt: String, kind: ScheduleKind, cron: String?,
        runAt: String?, timezone: String, needsDesktop: Bool, approvalMode: ApprovalMode,
        provider: ProviderName, enabled: Bool, lastSlot: String?, createdAt: String,
        blocked: ScheduleBlocked?, consecutiveFailures: Int? = nil,
        conversationID: String? = nil, createdBy: String? = nil
    ) {
        self.id = id
        self.goalID = goalID
        self.prompt = prompt
        self.kind = kind
        self.cron = cron
        self.runAt = runAt
        self.timezone = timezone
        self.needsDesktop = needsDesktop
        self.approvalMode = approvalMode
        self.provider = provider
        self.enabled = enabled
        self.lastSlot = lastSlot
        self.createdAt = createdAt
        self.blocked = blocked
        self.consecutiveFailures = consecutiveFailures
        self.conversationID = conversationID
        self.createdBy = createdBy
    }

    enum CodingKeys: String, CodingKey {
        case id
        case goalID = "goal_id"
        case prompt
        case kind
        case cron
        case runAt = "run_at"
        case timezone
        case needsDesktop = "needs_desktop"
        case approvalMode = "approval_mode"
        case provider
        case enabled
        case lastSlot = "last_slot"
        case createdAt = "created_at"
        case blocked
        case consecutiveFailures = "consecutive_failures"
        case conversationID = "conversation_id"
        case createdBy = "created_by"
    }
}
