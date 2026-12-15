import Foundation

/// One agent's steps in a run: agent 0 is the main agent, 1... are the
/// sub-agents it started, numbered by start order (task 539).
public struct RunStepGroup: Identifiable, Equatable, Sendable, Decodable {
    public var agent: Int
    public var steps: [ToolStep]

    public var id: Int { agent }

    public init(agent: Int, steps: [ToolStep]) {
        self.agent = agent
        self.steps = steps
    }
}

/// A run's steps as `GET /v1/runs/{id}/steps` returns them, grouped by
/// agent. Steps carry an account plus technical details, never raw
/// arguments, secrets or page text.
public struct RunSteps: Equatable, Sendable, Decodable {
    public var runID: String
    public var groups: [RunStepGroup]

    enum CodingKeys: String, CodingKey {
        case runID = "run_id"
        case groups
    }

    public init(runID: String, groups: [RunStepGroup]) {
        self.runID = runID
        self.groups = groups
    }
}

/// The section header over one agent's steps: "MAIN", then
/// "SUBAGENT 01", "SUBAGENT 02", ... as the reference shows them.
public func runStepGroupTitle(agent: Int) -> String {
    agent == 0 ? "MAIN" : String(format: "SUBAGENT %02d", agent)
}

/// What one step did, in words, in the given locale. The kind is the
/// engine's closed set; the target, where one is recorded, names the
/// site, app or file without carrying content.
public func runStepTitleText(for step: ToolStep, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue, table: String = activityActionsTable) -> String {
        String(localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module))
    }
    let title: String
    switch step.kind {
    case .pageOpen: title = word("Opened a page")
    case .pageRead: title = word("Read a page")
    case .pageAct: title = word("Acted on a page")
    case .pageSearch: title = word("Searched in a page")
    case .webSearch: title = word("Searched the web")
    case .webFetch: title = word("Fetched a page")
    case .appOpen: title = word("Opened an app")
    case .appRead: title = word("Looked at an app")
    case .appAct: title = word("Acted in an app")
    case .calendarRead: title = word("Looked at your calendar")
    case .calendarWrite: title = word("Updated your calendar")
    case .reminderWrite: title = word("Updated your reminders")
    case .memorySearch: title = word("Looked at past chats")
    case .memoryWrite: title = word("Updated its memory")
    case .soulWrite: title = word("Updated its instructions")
    case .identityWrite: title = word("Updated its identity")
    case .goalRead: title = word("Looked at your goals")
    case .goalWrite: title = word("Updated your goals")
    case .scheduleRead: title = word("Looked at your schedules")
    case .scheduleWrite: title = word("Updated your schedules")
    case .fileRead: title = word("Read a file")
    case .fileWrite: title = word("Wrote a file")
    case .fileMove: title = word("Moved a file")
    case .fileTrash: title = word("Moved a file to the trash")
    case .commandRun: title = word("Ran a command")
    case .approvalAsk: title = word("Asked for approval")
    case .subagentStart: title = word("Started a helper")
    case .unknown: title = word("Step")
    }
    if let target = step.target, !target.isEmpty {
        return "\(title) · \(target)"
    }
    return title
}

/// How one step ended, in words. Empty when the engine recorded no
/// outcome, so the row shows no invented result.
public func runStepResultText(for step: ToolStep, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue, table: String = activityActionsTable) -> String {
        String(localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module))
    }
    switch step.outcome {
    case .ok: return word("Done", table: "Shared")
    case .failed: return word("Failed", table: "Shared")
    case .denied: return word("Not allowed")
    case .timedOut: return word("Timed out")
    case .stopped: return word("Stopped")
    case .notSeen, .unknown: return ""
    }
}

/// The status chip over a run: completed, failed or stopped, in words.
public func runStatusText(for item: ActivityItem, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue, table: String = activityActionsTable) -> String {
        String(localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module))
    }
    switch item.state {
    case .finished: return word("Run completed")
    case .failed: return word("Failed", table: "Shared")
    case .interrupted: return word("Stopped")
    case .running: return word("Running")
    case .waiting: return word("Waiting for approval")
    case .unknown: return word("Run completed")
    }
}
