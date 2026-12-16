import Foundation

extension EngineMessageKind {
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
