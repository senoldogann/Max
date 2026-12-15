import Foundation

/// A fixed internal-job label projected by maxd.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the message, so the chat falls back to the stored text.
public enum EngineMessageKind: OpenEnum, Hashable {
    case ideasPrompt
    case ideasReady
    case memoryTidyPrompt
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "ideas_prompt": self = .ideasPrompt
        case "ideas_ready": self = .ideasReady
        case "memory_tidy_prompt": self = .memoryTidyPrompt
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .ideasPrompt: return "ideas_prompt"
        case .ideasReady: return "ideas_ready"
        case .memoryTidyPrompt: return "memory_tidy_prompt"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }


    var repeatsTitle: Bool {
        switch self {
        case .ideasPrompt, .memoryTidyPrompt: return true
        case .ideasReady: return false
        case .unknown: return false
        }
    }

    func text(locale: Locale) -> String {
        switch self {
        case .ideasPrompt:
            return String(localized: LocalizedStringResource("Generate ideas", table: "API", locale: locale, bundle: .module))
        case .ideasReady:
            return String(localized: LocalizedStringResource("Ideas are ready to review.", table: "API", locale: locale, bundle: .module))
        case .memoryTidyPrompt:
            return String(localized: LocalizedStringResource("Tidy up memory", table: "Shared", locale: locale, bundle: .module))
        case .unknown:
            return ""
        }
    }
}

/// Keep the unformatted wire text and kind together when saving an offline chat.
struct EngineMessageCopy: Hashable, Sendable {
    let kind: EngineMessageKind
    let rawText: String
}
