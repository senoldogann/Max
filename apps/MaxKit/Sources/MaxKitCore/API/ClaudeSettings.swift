import Foundation

/// The Claude reasoning effort Max's engine runs, mirroring the engine's `Effort`.
///
/// An unknown level from a newer engine decodes as `.unknown` and keeps its
/// wire value, so a settings screen still shows what the engine runs.
public enum ClaudeEffort: OpenEnum {
    case `default`
    case low
    case medium
    case high
    case unknown(String)

    /// The levels this build offers, in the order a settings row lists them.
    public static let offered: [ClaudeEffort] = [.default, .low, .medium, .high]

    public init(rawValue: String) {
        switch rawValue {
        case "default": self = .default
        case "low": self = .low
        case "medium": self = .medium
        case "high": self = .high
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown level round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .default: return "default"
        case .low: return "low"
        case .medium: return "medium"
        case .high: return "high"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a level this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The engine settings the Mac's Claude section edits: the model every run
/// asks the Claude Code CLI for, and its reasoning effort.
///
/// An empty model means the CLI's own choice, never a guess by Max.
public struct EngineSettings: Equatable, Sendable {
    public var claudeModel: String
    public var claudeEffort: ClaudeEffort

    public init(claudeModel: String, claudeEffort: ClaudeEffort) {
        self.claudeModel = claudeModel
        self.claudeEffort = claudeEffort
    }
}

/// `GET /v1/settings` as this build reads it: the keys the Claude section
/// edits, with what an older engine leaves out read as its defaults.
package struct EngineSettingsOut: Decodable {
    package var values: Values

    package struct Values: Decodable {
        package var claudeModel: String?
        package var claudeEffort: String?

        enum CodingKeys: String, CodingKey {
            case claudeModel = "claude_model"
            case claudeEffort = "claude_effort"
        }
    }

    package var settings: EngineSettings {
        EngineSettings(
            claudeModel: values.claudeModel ?? "",
            claudeEffort: ClaudeEffort(rawValue: values.claudeEffort ?? "default")
        )
    }
}

/// `GET`/`PUT /v1/settings/claude-choice` (task 629): the one Claude choice a
/// paired phone may read and write, with no other settings field.
package struct ClaudeChoiceOut: Decodable {
    package var claudeModel: String
    package var claudeEffort: String

    package var settings: EngineSettings {
        EngineSettings(
            claudeModel: claudeModel, claudeEffort: ClaudeEffort(rawValue: claudeEffort)
        )
    }

    enum CodingKeys: String, CodingKey {
        case claudeModel = "claude_model"
        case claudeEffort = "claude_effort"
    }
}

/// The body of `PUT /v1/settings`: only the keys the Claude section edits, so
/// the engine merges them into the file it owns.
package struct EngineSettingsBody: Encodable {
    package var claudeModel: String
    package var claudeEffort: String

    package init(claudeModel: String, claudeEffort: String) {
        self.claudeModel = claudeModel
        self.claudeEffort = claudeEffort
    }

    enum CodingKeys: String, CodingKey {
        case claudeModel = "claude_model"
        case claudeEffort = "claude_effort"
    }
}
