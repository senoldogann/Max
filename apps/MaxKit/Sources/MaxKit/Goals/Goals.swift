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

    public init(
        id: String, title: String, category: String, status: GoalStatus,
        progressNote: String, createdAt: String
    ) {
        self.id = id
        self.title = title
        self.category = category
        self.status = status
        self.progressNote = progressNote
        self.createdAt = createdAt
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case category
        case status
        case progressNote = "progress_note"
        case createdAt = "created_at"
    }
}

/// The body for creating a goal. Mirrors the engine's `GoalSpec`.
public struct GoalSpec: Codable, Equatable, Sendable {
    public var title: String
    public var category: String
    public var status: GoalStatus
    public var progressNote: String

    public init(title: String, category: String, status: GoalStatus, progressNote: String) {
        self.title = title
        self.category = category
        self.status = status
        self.progressNote = progressNote
    }

    enum CodingKeys: String, CodingKey {
        case title
        case category
        case status
        case progressNote = "progress_note"
    }
}

/// The body for updating a goal. Mirrors the engine's `GoalPatch`.
///
/// Only the fields that are set are sent: the engine merges the patch over the
/// stored goal, and an explicit null would fail its validation.
public struct GoalPatch: Codable, Equatable, Sendable {
    public var title: String?
    public var category: String?
    public var status: GoalStatus?
    public var progressNote: String?

    public init(
        title: String?, category: String?, status: GoalStatus?, progressNote: String?
    ) {
        self.title = title
        self.category = category
        self.status = status
        self.progressNote = progressNote
    }

    enum CodingKeys: String, CodingKey {
        case title
        case category
        case status
        case progressNote = "progress_note"
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(title, forKey: .title)
        try container.encodeIfPresent(category, forKey: .category)
        try container.encodeIfPresent(status, forKey: .status)
        try container.encodeIfPresent(progressNote, forKey: .progressNote)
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

    public init(
        id: String, goalID: String?, prompt: String, kind: ScheduleKind, cron: String?,
        runAt: String?, timezone: String, needsDesktop: Bool, approvalMode: ApprovalMode,
        provider: ProviderName, enabled: Bool, lastSlot: String?, createdAt: String,
        blocked: ScheduleBlocked?, consecutiveFailures: Int? = nil,
        conversationID: String? = nil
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
    }
}

/// Which part of the Goals screen a section is.
public enum GoalSectionKind: Equatable, Sendable {
    case tracking
    case goals
    case done
}

/// One section of the Goals screen: its kind, title, dot color and goals.
/// The completed section has no dot; it starts collapsed behind its header.
public struct GoalSection: Equatable, Sendable, Identifiable {
    public var id: String { title }
    public var kind: GoalSectionKind
    public var title: String
    public var dot: MaxTheme.ColorToken?
    public var goals: [Goal]

    public init(
        kind: GoalSectionKind, title: String, dot: MaxTheme.ColorToken?, goals: [Goal]
    ) {
        self.kind = kind
        self.title = title
        self.dot = dot
        self.goals = goals
    }
}

/// Groups goals into the screen's sections, per `docs/design.md`.
///
/// "Tracking" holds the goals being tracked and is always present, even when
/// empty, so the screen can say nothing is tracked yet. "Goals" holds the
/// active goals and is left out when there are none; a goal whose status
/// this build does not know reads there too, so it never vanishes from
/// the screen. Done goals get their own section at the end, also left
/// out when empty. The order inside a section is the order the goals
/// arrived in.
public func goalSections(_ goals: [Goal]) -> [GoalSection] {
    var sections = [
        GoalSection(
            kind: .tracking,
            title: String(localized: "Tracking", bundle: .module),
            dot: .statusGreen,
            goals: goals.filter { $0.status == .tracking }
        )
    ]
    let active = goals.filter { $0.status == .active || $0.status.isUnknown }
    if !active.isEmpty {
        sections.append(
            GoalSection(
                kind: .goals,
                title: String(localized: "Goals", bundle: .module),
                dot: .statusBlue, goals: active
            )
        )
    }
    let done = goals.filter { $0.status == .done }
    if !done.isEmpty {
        sections.append(
            GoalSection(
                kind: .done,
                title: String(localized: "Completed", bundle: .module),
                dot: nil, goals: done
            )
        )
    }
    return sections
}

/// The status an edit saves: tracking on means `tracking`; tracking off
/// returns a tracked goal to `active` and leaves `active` and `done` as they are.
public func editedGoalStatus(current: GoalStatus, tracking: Bool) -> GoalStatus {
    if tracking { return .tracking }
    return current == .tracking ? .active : current
}
