import Foundation

/// A fixed internal-job label projected by maxd. Unknown wire cases fail decoding.
public enum EngineMessageKind: String, Codable, Hashable, Sendable {
    case ideasPrompt = "ideas_prompt"
    case ideasReady = "ideas_ready"
    case memoryTidyPrompt = "memory_tidy_prompt"

    var repeatsTitle: Bool {
        switch self {
        case .ideasPrompt, .memoryTidyPrompt: return true
        case .ideasReady: return false
        }
    }

    func text(locale: Locale) -> String {
        switch self {
        case .ideasPrompt:
            return String(localized: LocalizedStringResource("Generate ideas", locale: locale, bundle: .module))
        case .ideasReady:
            return String(localized: LocalizedStringResource("Ideas are ready to review.", locale: locale, bundle: .module))
        case .memoryTidyPrompt:
            return String(localized: LocalizedStringResource("Tidy up memory", locale: locale, bundle: .module))
        }
    }
}

/// Keep the unformatted wire text and kind together when saving an offline chat.
struct EngineMessageCopy: Hashable, Sendable {
    let kind: EngineMessageKind
    let rawText: String
}
