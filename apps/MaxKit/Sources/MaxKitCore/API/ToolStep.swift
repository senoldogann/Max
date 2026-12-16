import Foundation

/// One tool call a run made, as the engine records it (task 548): an
/// account plus technical details, never content. ``target`` names a
/// site's host, an app or a file; no typed value, query or page text
/// rides in a step. ``agent`` is 0 for the main agent and ``depth`` its
/// nesting. ``startedAt`` stays the engine's ISO string, like the other
/// run timestamps MaxKit only displays.
public struct ToolStep: Equatable, Sendable, Decodable {
    public var callID: String
    public var agent: Int
    public var depth: Int
    public var kind: ToolStepKind
    public var tool: String
    public var target: String?
    public var outcome: ToolStepOutcome
    public var reason: ToolStepReason?
    public var counts: Counts
    public var startedAt: String
    public var durationMs: Int?

    /// How much a step touched, where the call itself said so.
    public struct Counts: Equatable, Sendable, Decodable {
        public var results: Int?
        public var files: Int?
        public var tabs: Int?
        public var items: Int?

        public init(results: Int? = nil, files: Int? = nil, tabs: Int? = nil, items: Int? = nil) {
            self.results = results
            self.files = files
            self.tabs = tabs
            self.items = items
        }
    }

    enum CodingKeys: String, CodingKey {
        case callID = "call_id"
        case agent
        case depth
        case kind
        case tool
        case target
        case outcome
        case reason
        case counts
        case startedAt = "started_at"
        case durationMs = "duration_ms"
    }
}

/// What one step did, from the engine's closed kind set. An unknown
/// kind from a newer engine decodes as ``unknown`` instead of dropping
/// the step, so the set can grow without breaking this build.
public enum ToolStepKind: OpenEnum {
    case pageOpen
    case pageRead
    case pageAct
    case pageSearch
    case webSearch
    case webFetch
    case appOpen
    case appRead
    case appAct
    case calendarRead
    case calendarWrite
    case reminderWrite
    case memorySearch
    case memoryWrite
    case soulWrite
    case identityWrite
    case goalRead
    case goalWrite
    case scheduleRead
    case scheduleWrite
    case fileRead
    case fileWrite
    case fileMove
    case fileTrash
    case commandRun
    case approvalAsk
    case subagentStart
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "page_open": self = .pageOpen
        case "page_read": self = .pageRead
        case "page_act": self = .pageAct
        case "page_search": self = .pageSearch
        case "web_search": self = .webSearch
        case "web_fetch": self = .webFetch
        case "app_open": self = .appOpen
        case "app_read": self = .appRead
        case "app_act": self = .appAct
        case "calendar_read": self = .calendarRead
        case "calendar_write": self = .calendarWrite
        case "reminder_write": self = .reminderWrite
        case "memory_search": self = .memorySearch
        case "memory_write": self = .memoryWrite
        case "soul_write": self = .soulWrite
        case "identity_write": self = .identityWrite
        case "goal_read": self = .goalRead
        case "goal_write": self = .goalWrite
        case "schedule_read": self = .scheduleRead
        case "schedule_write": self = .scheduleWrite
        case "file_read": self = .fileRead
        case "file_write": self = .fileWrite
        case "file_move": self = .fileMove
        case "file_trash": self = .fileTrash
        case "command_run": self = .commandRun
        case "approval_ask": self = .approvalAsk
        case "subagent_start": self = .subagentStart
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown value round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .pageOpen: return "page_open"
        case .pageRead: return "page_read"
        case .pageAct: return "page_act"
        case .pageSearch: return "page_search"
        case .webSearch: return "web_search"
        case .webFetch: return "web_fetch"
        case .appOpen: return "app_open"
        case .appRead: return "app_read"
        case .appAct: return "app_act"
        case .calendarRead: return "calendar_read"
        case .calendarWrite: return "calendar_write"
        case .reminderWrite: return "reminder_write"
        case .memorySearch: return "memory_search"
        case .memoryWrite: return "memory_write"
        case .soulWrite: return "soul_write"
        case .identityWrite: return "identity_write"
        case .goalRead: return "goal_read"
        case .goalWrite: return "goal_write"
        case .scheduleRead: return "schedule_read"
        case .scheduleWrite: return "schedule_write"
        case .fileRead: return "file_read"
        case .fileWrite: return "file_write"
        case .fileMove: return "file_move"
        case .fileTrash: return "file_trash"
        case .commandRun: return "command_run"
        case .approvalAsk: return "approval_ask"
        case .subagentStart: return "subagent_start"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a value this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// How one step ended. ``notSeen`` is the wire's ``unknown``: the
/// engine never saw the outcome, as for the CLI's own web search. It is
/// a known value, distinct from ``unknown`` for a future outcome this
/// build does not know yet.
public enum ToolStepOutcome: OpenEnum {
    case ok
    case failed
    case denied
    case timedOut
    case stopped
    case notSeen
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "ok": self = .ok
        case "failed": self = .failed
        case "denied": self = .denied
        case "timed_out": self = .timedOut
        case "stopped": self = .stopped
        case "unknown": self = .notSeen
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown value round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .ok: return "ok"
        case .failed: return "failed"
        case .denied: return "denied"
        case .timedOut: return "timed_out"
        case .stopped: return "stopped"
        case .notSeen: return "unknown"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a value this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Why a step did not simply succeed, as the engine's closed codes.
/// An unknown code from a newer engine decodes as ``unknown``.
public enum ToolStepReason: OpenEnum {
    case ownerDenied
    case approvalExpired
    case alreadyAsking
    case policyBlocked
    case policyUnreadable
    case hardDenied
    case unshowable
    case ownerControl
    case runEnded
    case cancelled
    case toolError
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "owner_denied": self = .ownerDenied
        case "approval_expired": self = .approvalExpired
        case "already_asking": self = .alreadyAsking
        case "policy_blocked": self = .policyBlocked
        case "policy_unreadable": self = .policyUnreadable
        case "hard_denied": self = .hardDenied
        case "unshowable": self = .unshowable
        case "owner_control": self = .ownerControl
        case "run_ended": self = .runEnded
        case "cancelled": self = .cancelled
        case "tool_error": self = .toolError
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown value round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .ownerDenied: return "owner_denied"
        case .approvalExpired: return "approval_expired"
        case .alreadyAsking: return "already_asking"
        case .policyBlocked: return "policy_blocked"
        case .policyUnreadable: return "policy_unreadable"
        case .hardDenied: return "hard_denied"
        case .unshowable: return "unshowable"
        case .ownerControl: return "owner_control"
        case .runEnded: return "run_ended"
        case .cancelled: return "cancelled"
        case .toolError: return "tool_error"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a value this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}
