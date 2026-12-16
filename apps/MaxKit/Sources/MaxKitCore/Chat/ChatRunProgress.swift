/// The fixed caption and accessibility announcement a progress row may show.
/// None of the engine's tool names, arguments, targets or message text are
/// carried into this display value.
public enum ChatProgressKind: Equatable, Sendable {
    case openingPage
    case readingPage
    case usingPage
    case searching
    case usingApp
    case calendar
    case memory
    case planning
    case files
    case command
    case helper
    case waitingForApproval
    case waitingForSecret
    case waitingForHelp
    case ownerResponded
    case stepRefused
    case stepFailed
    case stepStopped
    case finished
    case failed
    case stopped
}

/// Pure progress projection for one run. The caller owns the run identity and
/// starts a fresh projection when switching to another run. A repeated kind
/// is the same caption and should not produce another announcement.
public struct ChatRunProgress: Equatable, Sendable {
    private var lastStep: ChatProgressKind?
    private var approvals: Set<String> = []
    private var secrets: Set<String> = []
    private var helps: Set<String> = []
    private var terminal: ChatProgressKind?

    public init() {}

    public var kind: ChatProgressKind? {
        if let terminal { return lastStep == nil ? nil : terminal }
        if !approvals.isEmpty { return .waitingForApproval }
        if !secrets.isEmpty { return .waitingForSecret }
        if !helps.isEmpty { return .waitingForHelp }
        return lastStep
    }

    /// Never inserts, delays, or interprets a text delta. The chat
    /// transcript still owns acknowledgements, answers and actionable cards.
    public func applying(_ event: RunEvent) -> Self {
        guard terminal == nil else { return self }
        var next = self
        switch event {
        case .toolCall(_, let name, _):
            if let kind = Self.callKind(name) { next.lastStep = kind }
        case .toolStep(let step):
            // A helper's detailed work belongs in View work, not the main row.
            if let kind = Self.recordedKind(step) { next.lastStep = kind }
        case .approvalRequested(let request):
            if next.approvals.insert(request.id).inserted, next.lastStep == nil {
                next.lastStep = .waitingForApproval
            }
        case .approvalResolved(let id, let status):
            if next.approvals.remove(id) != nil {
                next.afterOwnerResponse(refused: status == .denied || status == .expired)
            }
        case .secretRequested(let request):
            if next.secrets.insert(request.id).inserted, next.lastStep == nil {
                next.lastStep = .waitingForSecret
            }
        case .secretResolved(let id, let status, _):
            if status != .pending, next.secrets.remove(id) != nil {
                next.afterOwnerResponse(refused: status == .cancelled || status == .expired)
            }
        case .helpRequested(let request):
            if next.helps.insert(request.id).inserted, next.lastStep == nil {
                next.lastStep = .waitingForHelp
            }
        case .helpResolved(let id, let status):
            if status != .pending, next.helps.remove(id) != nil {
                next.afterOwnerResponse(refused: status == .stopped)
            }
        case .stepRefused:
            next.lastStep = .stepRefused
        case .done:
            next.finish(.finished)
        case .error(let code, _, _):
            next.finish(code == .interrupted ? .stopped : .failed)
        case .started, .textDelta, .usage, .recoveryStep:
            break
        }
        return next
    }

    private mutating func afterOwnerResponse(refused: Bool) {
        if refused {
            lastStep = .stepRefused
        } else if lastStep == .waitingForApproval || lastStep == .waitingForSecret
            || lastStep == .waitingForHelp
        {
            lastStep = .ownerResponded
        }
    }

    private mutating func finish(_ kind: ChatProgressKind) {
        terminal = kind
        approvals.removeAll()
        secrets.removeAll()
        helps.removeAll()
    }

    /// An actual call start gives an immediate row for a known work tool,
    /// even if the engine does not record a step until the call returns.
    /// Answer-only tools and names from other MCP namespaces are not work
    /// signals. Typed step events cover the rest without guessing a kind.
    private static func callKind(_ name: String) -> ChatProgressKind? {
        let prefix = "mcp__max__"
        let tool = name.hasPrefix(prefix) ? String(name.dropFirst(prefix.count)) : name
        switch tool {
        case "browser_navigate", "browser_history", "safari_open": return .openingPage
        case "browser_look", "browser_extract", "browser_links", "web_fetch", "safari_read":
            return .readingPage
        case "browser_act", "browser_action_run", "browser_upload", "safari_act": return .usingPage
        case "web_search", "browser_find", "flight_search": return .searching
        case "desktop_act", "desktop_look", "desktop_search", "mail_read", "mail_search":
            return .usingApp
        case "calendar_events", "reminders_list": return .calendar
        case "memory_recall", "memory_write", "memory_edit", "memory_append": return .memory
        case "shell_run": return .command
        case "subagent": return .helper
        default: return nil
        }
    }

    /// A step records an observed action, not a promise of success.
    /// An approval summary records a decision; only a card's request event
    /// can turn on the waiting caption.
    private static func recordedKind(_ step: ToolStep) -> ChatProgressKind? {
        guard step.agent == 0, step.depth == 0, step.kind != .approvalAsk, !step.kind.isUnknown
        else { return nil }
        switch step.outcome {
        case .denied: return .stepRefused
        case .failed, .timedOut: return .stepFailed
        case .stopped: return .stepStopped
        case .ok, .notSeen, .unknown: break
        }
        switch step.kind {
        case .pageOpen: return .openingPage
        case .pageRead, .webFetch: return .readingPage
        case .pageAct: return .usingPage
        case .pageSearch, .webSearch: return .searching
        case .appOpen, .appRead, .appAct: return .usingApp
        case .calendarRead, .calendarWrite, .reminderWrite: return .calendar
        case .memorySearch, .memoryWrite, .soulWrite, .identityWrite: return .memory
        case .goalRead, .goalWrite, .scheduleRead, .scheduleWrite: return .planning
        case .fileRead, .fileWrite, .fileMove, .fileTrash: return .files
        case .commandRun: return .command
        case .subagentStart: return .helper
        case .approvalAsk, .unknown: return nil
        }
    }
}
