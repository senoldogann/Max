import Foundation

/// A goal's lifecycle state, mirroring the engine's `GoalStatus`.
public enum GoalStatus: String, Codable, Equatable, Sendable {
    case tracking
    case active
    case done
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
public enum ScheduleKind: String, Codable, Equatable, Sendable {
    case cron
    case once
}

/// How much a schedule may do without asking, mirroring the engine's `ApprovalMode`.
public enum ApprovalMode: String, Codable, Equatable, Sendable {
    case fullAuto = "full_auto"
    case askRisky = "ask_risky"
}

/// Which provider runs a schedule, mirroring the engine's `ProviderName`.
public enum ProviderName: String, Codable, Equatable, Sendable {
    case claudeSubscription = "claude-subscription"
    case claudeAPI = "claude-api"
    case opencodeGo = "opencode-go"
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

    public init(
        id: String, goalID: String?, prompt: String, kind: ScheduleKind, cron: String?,
        runAt: String?, timezone: String, needsDesktop: Bool, approvalMode: ApprovalMode,
        provider: ProviderName, enabled: Bool, lastSlot: String?, createdAt: String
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
    }
}

/// One section of the Goals screen: its title, its dot color and its goals.
public struct GoalSection: Equatable, Sendable, Identifiable {
    public var id: String { title }
    public var title: String
    public var dot: MaxTheme.ColorToken
    public var goals: [Goal]

    public init(title: String, dot: MaxTheme.ColorToken, goals: [Goal]) {
        self.title = title
        self.dot = dot
        self.goals = goals
    }
}

/// Groups goals into the screen's sections, per `docs/design.md`.
///
/// "Tracking" holds the goals being tracked, "Goals" holds the rest. Done goals
/// sort last inside their section; the remaining order is kept. Empty sections
/// are left out.
public func goalSections(_ goals: [Goal]) -> [GoalSection] {
    let tracking = doneLast(goals.filter { $0.status == .tracking })
    let rest = doneLast(goals.filter { $0.status != .tracking })
    var sections: [GoalSection] = []
    if !tracking.isEmpty {
        sections.append(GoalSection(title: "Tracking", dot: .statusGreen, goals: tracking))
    }
    if !rest.isEmpty {
        sections.append(GoalSection(title: "Goals", dot: .statusBlue, goals: rest))
    }
    return sections
}

/// The status an edit saves: tracking on means `tracking`; tracking off
/// returns a tracked goal to `active` and leaves `active` and `done` as they are.
public func editedGoalStatus(current: GoalStatus, tracking: Bool) -> GoalStatus {
    if tracking { return .tracking }
    return current == .tracking ? .active : current
}

/// The goals in order, with the done ones moved to the end.
private func doneLast(_ goals: [Goal]) -> [Goal] {
    goals.sorted { lhs, rhs in
        switch (lhs.status == .done, rhs.status == .done) {
        case (false, true): return true
        case (true, false): return false
        case (_, _): return false
        }
    }
}
