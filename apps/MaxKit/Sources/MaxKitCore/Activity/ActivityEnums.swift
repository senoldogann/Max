import Foundation

/// What Max did, as `GET /v1/activity` names it. Mirrors the engine's `ActivityKind`.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the whole activity list, so the row still shows.
public enum ActivityKind: OpenEnum {
    case chat
    case scheduled
    case interrupted
    case failed
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "chat": self = .chat
        case "scheduled": self = .scheduled
        case "interrupted": self = .interrupted
        case "failed": self = .failed
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .chat: return "chat"
        case .scheduled: return "scheduled"
        case .interrupted: return "interrupted"
        case .failed: return "failed"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The glyph the engine gives an activity item. Mirrors the engine's `ActivityIcon`.
///
/// An unknown icon from a newer engine decodes as `.unknown` instead of
/// failing the whole activity list.
public enum ActivityIcon: OpenEnum {
    case chat
    case clock
    case alert
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "chat": self = .chat
        case "clock": self = .clock
        case "alert": self = .alert
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown icon round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .chat: return "chat"
        case .clock: return "clock"
        case .alert: return "alert"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent an icon this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// What state a row is in: waiting for the owner's decision, running
/// while the run is still in flight, or the run's outcome once it ends.
/// Mirrors the engine's `ActivityState`.
///
/// An unknown state from a newer engine decodes as `.unknown` instead of
/// failing the whole activity list, so the row still shows its detail.
public enum ActivityState: OpenEnum {
    case waiting
    case running
    case finished
    case failed
    case interrupted
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "waiting": self = .waiting
        case "running": self = .running
        case "finished": self = .finished
        case "failed": self = .failed
        case "interrupted": self = .interrupted
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown state round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .waiting: return "waiting"
        case .running: return "running"
        case .finished: return "finished"
        case .failed: return "failed"
        case .interrupted: return "interrupted"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a state this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The catalog table the action words live in: `ActivityActions.xcstrings`,
/// so the Activity strings stay together instead of spreading through the
/// shared `Localizable.xcstrings`.
package let activityActionsTable = "ActivityActions"

/// What Max did in one run, as `GET /v1/activity` names it. Mirrors the
/// engine's `ActivityActionKind`.
///
/// The set is closed: the engine never sends a tool id, so a row can show
/// words in every language instead of code. An unknown kind from a newer
/// engine decodes as `.unknown` instead of failing the whole list.
public enum ActivityActionKind: OpenEnum {
    case browsedWeb
    case usedMac
    case readGoals
    case updatedGoals
    case readMemory
    case updatedMemory
    case startedSubagent
    case replied
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "browsed_web": self = .browsedWeb
        case "used_mac": self = .usedMac
        case "read_goals": self = .readGoals
        case "updated_goals": self = .updatedGoals
        case "read_memory": self = .readMemory
        case "updated_memory": self = .updatedMemory
        case "started_subagent": self = .startedSubagent
        case "replied": self = .replied
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .browsedWeb: return "browsed_web"
        case .usedMac: return "used_mac"
        case .readGoals: return "read_goals"
        case .updatedGoals: return "updated_goals"
        case .readMemory: return "read_memory"
        case .updatedMemory: return "updated_memory"
        case .startedSubagent: return "started_subagent"
        case .replied: return "replied"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// What a row's title is: the run's prompt, or one of the engine's own
/// fallbacks. Mirrors the engine's `ActivityTitleKind`.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the whole activity list, so the row still shows its title.
public enum ActivityTitleKind: OpenEnum {
    case prompt
    case scheduled
    case chat
    case restarted
    case memoryTidy
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "prompt": self = .prompt
        case "scheduled": self = .scheduled
        case "chat": self = .chat
        case "restarted": self = .restarted
        case "memory_tidy": self = .memoryTidy
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .prompt: return "prompt"
        case .scheduled: return "scheduled"
        case .chat: return "chat"
        case .restarted: return "restarted"
        case .memoryTidy: return "memory_tidy"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}
