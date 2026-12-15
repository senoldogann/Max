import Foundation

/// Who supplied the displayed title. The engine's legacy English is not display copy.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the whole conversation, so the drawer falls back to the stored title.
public enum ConversationTitleKind: OpenEnum {
    case literal
    case ideas
    case memoryTidy
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "literal": self = .literal
        case "ideas": self = .ideas
        case "memory_tidy": self = .memoryTidy
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .literal: return "literal"
        case .ideas: return "ideas"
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

public enum ConversationTitleError: Error, Equatable {
    case missingKind
}
